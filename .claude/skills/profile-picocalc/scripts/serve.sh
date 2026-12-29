#!/bin/sh
# Start MeshTerm on this console each time drive_display.py asks for it.
#
# For a measurement, MeshTerm must run on the console itself, with the keyboard and the
# display of the handheld. This script runs in the shell of the console: a person types
# `sh serve.sh`, or `drive_display.py --serve` types it. Then it waits for a request
# file, runs MeshTerm, and records the exit status. It ends when the tool asks, when a
# person presses Ctrl-C, or after ten minutes with no request.
#
# A request is one line: a mode, and then, if you want, a source: a tree to run MeshTerm
# from (a copy of the repository with a change to measure), or a program that wraps
# MeshTerm (trace_display.py).
#
#   console        meshterm
#   own            meshterm --own-display
#   console-mock   meshterm --mock, with a home directory of its own
#   own-mock       meshterm --own-display --mock, with a home directory of its own

DIR=$(cd "$(dirname "$0")" && pwd)
RUN="$DIR/run"
VENV="$HOME/MeshTerm/.venv/bin"
mkdir -p "$RUN"
rm -f "$RUN/request" "$RUN/stop" "$RUN/pid" "$RUN/exit"
echo "$$" > "$RUN/serve.pid"
trap 'rm -f "$RUN/serve.pid"' EXIT
trap 'exit 130' INT TERM
echo "serve.sh: this console runs MeshTerm for measurements. Ctrl-C ends it."

# Drop the keys that someone pressed while no program read them. If they stay, the
# next program gets them: MeshTerm, or the shell at the end.
drop_keys() {
    "$VENV/python" -S -c 'import termios; termios.tcflush(0, termios.TCIFLUSH)' 2>/dev/null
}

start() {
    mode=$1
    source_tree=$2
    case "$mode" in
        console) set -- ;;
        own) set -- --own-display ;;
        console-mock) set -- --mock ;;
        own-mock) set -- --own-display --mock ;;
        *)
            echo "serve.sh: no mode is called '$mode'"
            return 64
            ;;
    esac
    mock_home=""
    case "$mode" in *-mock) mock_home="$RUN/home" ;; esac
    # The inner shell writes its process id and then becomes MeshTerm, so the tool
    # knows which process it started.
    MT_HOME="$mock_home" MT_SOURCE="$source_tree" MT_RUN="$RUN" MT_VENV="$VENV" sh -c '
        if [ -n "$MT_HOME" ]; then
            export MESHTERM_HOME="$MT_HOME" MESHTERM_EMULATOR_FONTS="$HOME/.meshterm/fonts"
        fi
        run="$MT_RUN" venv="$MT_VENV" source_tree="$MT_SOURCE"
        unset MT_HOME MT_SOURCE MT_RUN MT_VENV
        # An empty console: the tool then reads only what this start of MeshTerm drew.
        printf "\\033[H\\033[2J"
        echo "$$" > "$run/pid"
        if [ -f "$source_tree" ]; then
            # A program that wraps MeshTerm, as trace_display.py does.
            exec "$venv/python" "$source_tree" "$@"
        elif [ -n "$source_tree" ]; then
            cd "$source_tree" && exec "$venv/python" -m meshterm "$@"
        fi
        exec "$venv/meshterm" "$@"
    ' sh "$@"
}

idle=0
while [ ! -e "$RUN/stop" ] && [ "$idle" -lt 3000 ]; do
    if [ -e "$RUN/request" ]; then
        read -r mode source_tree < "$RUN/request"
        rm -f "$RUN/request" "$RUN/exit"
        idle=0
        drop_keys
        start "$mode" "$source_tree"
        echo "$?" > "$RUN/exit.new"
        mv "$RUN/exit.new" "$RUN/exit"
        rm -f "$RUN/pid"
    else
        sleep 0.2
        idle=$((idle + 1))
    fi
done
drop_keys
rm -f "$RUN/stop"
echo "serve.sh: done."
