#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
# Use the app's real Codable model and EventKit implementation. Only the store and network are mocked.
{ echo 'import Foundation'
  echo 'import Combine'
  sed -n '/^struct MoloTodoItem:/,/^}/p; /^@MainActor enum ReminderCacheUpgrade {/,/^}/p' Molo/MoloAPI.swift
} > "$d/Todo.swift"
swiftc -swift-version 5 -target "$(uname -m)-apple-macosx14.0" Molo/PhoneReminders.swift "$d/Todo.swift" Tests/PhoneRemindersTests.swift -o "$d/test"
"$d/test"
swiftc ../../review/molo_ek_reminders.swift -o "$d/mac-helper"
swiftc -frontend -parse Molo/*.swift
