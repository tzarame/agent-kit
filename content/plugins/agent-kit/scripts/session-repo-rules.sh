#!/usr/bin/env bash
# session-repo-rules.sh - a SessionStart hook: gives the session the page of the rules of the GitHub repository of
# its folder (repo-rules, openspec/changes/repo-rules, G4). It runs at each start, resume, clear and compaction, for
# every session: the kit's, a built agent's and a worker's too (a worker commits, and the page holds git's rules for
# a commit). It never fails: any error, a missing command or a timeout ends in exit 0 with at most one line.
d=$(dirname "$(readlink -f "$0")")/..
# a folder that is no git repository, or whose remote origin is not on GitHub, gets nothing
url=$(git remote get-url origin 2>/dev/null) || exit 0
printf '%s\n' "$url" | grep -Eq '^(https://([^@/]+@)?|ssh://(git@)?|git@)github\.com(:[0-9]+)?[:/]' || exit 0
# the plugin's own command, with no option and no stdin; its own limit is 8 seconds, this one is less than the hook's 15
out=$(timeout 14 "$d/bin/repo-rules" < /dev/null 2>/dev/null)
rc=$?
if [ "$rc" -eq 0 ]; then
  [ -n "$out" ] && printf '%s\n' "$out"
elif [ "$rc" -eq 124 ]; then
  echo "The rules of this repository were not read in time; repo-rules --fresh reads them."
fi
exit 0
