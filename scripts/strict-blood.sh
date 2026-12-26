#!/bin/sh
# Blood can report warnings and advice on either stream and still exit 0.
output=$(blood "$1" --format=compact --no-color 2>&1)
status=$?
printf '%s\n' "$output"
if [ "$status" -ne 0 ]; then
    exit "$status"
fi

if printf '%s\n' "$output" | grep -Eq '(^|: )(warning|advice)(:|[[:space:]]|$)'; then
    exit 1
fi
