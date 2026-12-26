#!/bin/sh
# Blood can report warnings and advice on either stream and still exit 0.
output=$(blood "$1" --format=compact --no-color 2>&1)
status=$?
printf '%s\n' "$output"
if [ "$status" -ne 0 ]; then
    exit "$status"
fi

# Only grep's no-match status is clean. A match or a search error blocks the commit.
scan=0
printf '%s\n' "$output" | grep -Eq '(^|: )(warning|advice)(:|[[:space:]]|$)' || scan=$?
[ "$scan" -eq 1 ]
