#!/usr/bin/env sh
# Run from the checkout root. Both Mac architectures test the same executable.
set -eu

manifest=cli/terminal/Cargo.toml
if [ "$(uname -s)" != Darwin ]; then
  exec cargo build --locked --release --manifest-path "$manifest"
fi

rustup target add --toolchain stable aarch64-apple-darwin x86_64-apple-darwin
for target in aarch64-apple-darwin x86_64-apple-darwin; do
  rustup run stable cargo build --locked --release --manifest-path "$manifest" --target "$target"
done

out=cli/terminal/target
mkdir -p "$out/release"
lipo -create "$out/aarch64-apple-darwin/release/omnix" \
  "$out/x86_64-apple-darwin/release/omnix" -output "$out/release/omnix-universal"
codesign --force --sign - "$out/release/omnix-universal"
codesign --verify --all-architectures "$out/release/omnix-universal"
lipo "$out/release/omnix-universal" -verify_arch arm64
lipo "$out/release/omnix-universal" -verify_arch x86_64
mv "$out/release/omnix-universal" "$out/release/omnix"
