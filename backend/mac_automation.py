
import subprocess


def run_applescript(script: str):
    """Execute an AppleScript command on macOS."""
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=10
        )

        if result.returncode != 0:
            return {
                "success": False,
                "message": result.stderr.strip()
            }

        return {
            "success": True,
            "message": result.stdout.strip() or "Action completed."
        }

    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "message": "The command timed out."
        }

    except Exception as error:
        return {
            "success": False,
            "message": str(error)
        }


def spotify_play():
    return run_applescript(
        'tell application "Spotify" to play'
    )


def spotify_pause():
    return run_applescript(
        'tell application "Spotify" to pause'
    )


def spotify_next():
    return run_applescript(
        'tell application "Spotify" to next track'
    )


def spotify_previous():
    return run_applescript(
        'tell application "Spotify" to previous track'
    )


def spotify_status():
    """Retrieve Spotify playback and currently playing track details."""

    script = '''
    tell application "Spotify"
        set currentState to (player state as string)
        set trackName to ""
        set artistName to ""
        set albumName to ""
        set trackDuration to 0
        set currentPosition to 0

        if currentState is not "stopped" then
            set trackName to name of current track
            set artistName to artist of current track
            set albumName to album of current track
            set trackDuration to duration of current track
            set currentPosition to player position
        end if

        set currentVolume to sound volume

        return currentState & "|||" & trackName & "|||" & artistName & "|||" & albumName & "|||" & trackDuration & "|||" & currentPosition & "|||" & currentVolume
    end tell
    '''

    result = run_applescript(script)

    if not result["success"]:
        return result

    try:
        values = result["message"].split("|||")

        if len(values) != 7:
            raise ValueError("Unexpected Spotify response.")

        state, track, artist, album, duration, position, volume = values

        return {
            "success": True,
            "message": state,
            "playing": state == "playing",
            "track": track,
            "artist": artist,
            "album": album,
            "duration": int(duration),
            "position": float(position),
            "volume": int(volume)
        }

    except Exception as error:
        return {
            "success": False,
            "message": str(error)
        }


def spotify_volume(level: int):
    """Set Spotify volume between 0 and 100."""

    if not isinstance(level, int) or not 0 <= level <= 100:
        return {
            "success": False,
            "message": "Volume must be between 0 and 100."
        }

    return run_applescript(
        f'tell application "Spotify" to set sound volume to {level}'
    )
