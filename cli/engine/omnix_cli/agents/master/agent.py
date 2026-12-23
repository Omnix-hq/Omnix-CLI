"""State-aware Master Agent implementation."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from omnix_cli.agents.master.context_builder import MasterContextBuilder
from omnix_cli.agents.master.intent import parse_decision
from omnix_cli.agents.master.memory_manager import record_updates
from omnix_cli.agents.master.models import Build, Decision, MasterAgentTurn, Preview, Reply
from omnix_cli.agents.master.prompts import (
    BUILD_REVIEW,
    MASTER_SYSTEM_PROMPT,
    PREVIEW_REVIEW,
    master_input,
)
from omnix_cli.core.preview import manage_preview
from omnix_cli.core.settings import Settings
from omnix_cli.core.state_manager import StateManager
from omnix_cli.memory.memory_manager import MemoryManager
from omnix_cli.orchestrator.autonomous import AutonomousOrchestrator, DefaultBuildPhaseRunner
from omnix_cli.providers.registry import ProviderRegistry, build_default_provider_registry
from omnix_cli.schemas.build import BuildOutcome, BuildReport
from omnix_cli.schemas.memory import ConversationRole
from omnix_cli.schemas.tasks import AgentRole


class MasterAgent:
    """User-facing project manager backed by persistent memory."""

    def __init__(
        self,
        memory_manager: MemoryManager,
        *,
        state_manager: StateManager | None = None,
        context_builder: MasterContextBuilder | None = None,
        provider_registry: ProviderRegistry | None = None,
        settings: Settings | None = None,
        progress_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.memory_manager = memory_manager
        self.state_manager = state_manager or memory_manager.state_manager
        self.context_builder = context_builder or MasterContextBuilder(
            self.state_manager,
            memory_manager,
        )
        self.settings = settings or Settings()
        self.provider_registry = provider_registry
        self.progress_callback = progress_callback
        self.last_build_report: BuildReport | None = None
        self.action_failed = False

    async def handle_message(self, message: str) -> str:
        """Handle a user message, update memory, and return the Master response."""

        normalized_message = message.strip()
        if not normalized_message:
            msg = "Chat messages cannot be empty."
            raise ValueError(msg)
        self.last_build_report = None
        self.action_failed = False

        context = self.context_builder.build_context()
        self.memory_manager.add_conversation(ConversationRole.USER, normalized_message)
        provider_name, model_name, decision = await self._decide(normalized_message, context)
        goal, decisions = record_updates(self.memory_manager, decision)
        if isinstance(decision, Build):
            response = await self._build_project(decision.goal)
            self.action_failed = (
                self.last_build_report is None
                or self.last_build_report.outcome != BuildOutcome.SUCCESS
            )
        elif isinstance(decision, Preview):
            try:
                response = await asyncio.to_thread(
                    manage_preview, self.state_manager.workspace, decision.action, decision.port
                )
            except (OSError, ValueError) as exc:
                self.action_failed = True
                response = f"Preview failed: {exc}"
        else:
            response = decision.text

        self.memory_manager.add_conversation(ConversationRole.ASSISTANT, response)
        turn = MasterAgentTurn(
            user_message=normalized_message,
            assistant_response=response,
            action=decision.action,
            detected_goal=goal,
            detected_decisions=decisions,
            provider=provider_name,
            model=model_name,
        )
        self.memory_manager.record_agent_output(
            role=AgentRole.MASTER,
            summary="Handled Master Agent conversation",
            content={
                **turn.model_dump(mode="json"),
                "phase": "2",
            },
        )
        return response

    async def _build_project(self, goal: str) -> str:
        models = self.state_manager.load_models()
        missing = [
            role.value
            for role in AgentRole
            if not (assignment := models.assignment_for(role))
            or not assignment.provider
            or not assignment.model
        ]
        if missing:
            return (
                "Configure all roles with omnix config --set role=provider:model, "
                "then send the request again. "
                f"Missing model assignments: {', '.join(missing)}. No build was started."
            )
        runner = DefaultBuildPhaseRunner(
            self.state_manager,
            provider_registry=self.provider_registry,
            settings=self.settings,
        )
        orchestrator = AutonomousOrchestrator(
            self.state_manager,
            phase_runner=runner,
            memory_manager=self.memory_manager,
            progress_callback=self.progress_callback,
        )
        report = await orchestrator.build(goal)
        self.last_build_report = report
        if report.outcome == BuildOutcome.SUCCESS:
            return (
                f"Build {report.run_id} completed. Generated {report.artifacts_generated} "
                f"artifacts. QA score: {report.final_quality_score}. "
                "Review /artifacts and /build-status. Model QA does not run local tests."
            )
        detail = (
            report.failures[-1].message
            if report.failures
            else (
                report.completion_reason.value
                if report.completion_reason
                else "Inspect /build-status."
            )
        )
        return (
            f"Build {report.run_id} {report.status.value}: {detail}\n"
            "Partial results are saved. Use /build-status to inspect them."
        )

    async def _decide(self, message: str, context: str) -> tuple[str | None, str | None, Decision]:
        assignment = self.state_manager.load_models().master
        if not assignment or not assignment.provider or not assignment.model:
            return (
                None,
                None,
                Reply(
                    action="reply",
                    text=(
                        "Master Agent recorded the conversation. No action was taken. "
                        "Set master with omnix config --set master=provider:model "
                        "for model-backed chat and actions."
                    ),
                ),
            )

        registry = self.provider_registry or build_default_provider_registry(self.settings)
        provider = registry.create(assignment.provider, model=assignment.model)
        prompt = master_input(context, message)
        response = await provider.generate(
            prompt, system_prompt=MASTER_SYSTEM_PROMPT, temperature=0
        )
        decision = parse_decision(response)
        if isinstance(decision, Build):
            # Check intent independently before committing goals or invoking specialist agents.
            review = await provider.generate(
                f"{prompt}\nProposed action: implement software now: {decision.goal}",
                system_prompt=BUILD_REVIEW,
                temperature=0,
            )
            if review.strip() != "YES":
                decision = Reply(
                    action="reply",
                    text="Should I start implementing this now, or keep discussing it?",
                )
        elif isinstance(decision, Preview) and decision.action != "preview_status":
            # Independently check the direction without suggesting the first model's answer.
            limit = max(0, self.context_builder.recent_conversation_limit)
            previous = self.memory_manager.get_recent_conversations(limit + 1)[:-1]
            history = [f"{turn.role.value}: {turn.content}" for turn in previous]
            review = await provider.generate(
                f"Prior conversation: {history}\nCurrent user message: {message}",
                system_prompt=PREVIEW_REVIEW,
                temperature=0,
            )
            expected = "START" if decision.action == "start_preview" else "STOP"
            if review.strip() != expected:
                decision = Reply(
                    action="reply",
                    text="Should I start a local preview, stop it, or just explain how it works?",
                )
        return provider.provider_name, provider.model, decision
