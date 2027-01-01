#!/bin/sh
# Probe only. Require the production transport policy, then permit only file.
set -eu
[ -z "${DECK_FORGE_USER_PATH+x}${SSH_AUTH_SOCK+x}${GNUPGHOME+x}" ] || exit 1
[ "$GIT_ALLOW_PROTOCOL" = https ] && [ "$GIT_CONFIG_GLOBAL" = /dev/null ] || exit 1
case " $* " in
    *" credential.helper= "*"gh auth git-credential "*) ;;
    *) exit 1 ;;
esac
stage=
if [ -f "$HOME/kill" ]; then stage=$(cat "$HOME/kill"); fi
op=
replaced=false
previous=
for arg do
    shift
    case "$arg" in
        ls-remote|push|fetch) op=$arg ;;
        --force) exit 1 ;;
        https://github.com/owner/repo.git)
            [ "$previous" = -- ] || exit 1
            arg=$HOME/origin
            replaced=true ;;
    esac
    previous=$arg
    set -- "$@" "$arg"
done
[ "$replaced" = true ] && [ -n "$op" ] || exit 1
export GIT_ALLOW_PROTOCOL=file
if [ "$stage" = "$op-intent" ]; then kill -9 "$PPID"; exit; fi
if [ "$op" = push ]; then
    ref=${previous#*:}
    case "$ref" in refs/heads/deck/issue-1-forge|refs/heads/deck/task-*) ;; *) exit 1 ;; esac
    case " $* " in
        *" --force-with-lease=$ref: -- "*) ;;
        *" --force-with-lease=$ref:$(cat "$HOME/origin/$ref") -- "*) ;;
        *) exit 1 ;;
    esac
    case "$previous" in +*) exit 1 ;; esac
    if [ -f "$HOME/race" ]; then
        /usr/bin/git -C "$HOME/origin" update-ref refs/heads/deck/issue-1-forge "$(cat "$HOME/base")"
    fi
    if [ -f "$HOME/disconnected" ]; then exit 128; fi
    printf 1 >> "$HOME/pushes"
fi
if [ "$stage" = "$op-effect" ]; then
    /usr/bin/git "$@"
    kill -9 "$PPID"
    exit
fi
exec /usr/bin/git "$@"
