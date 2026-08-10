"""Basic image check.

Usage:
    export SAFEREEL_API_KEY=sr_live_...
    python examples/basic_image_check.py path/to/image.jpg
"""

import sys

import safereel


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else "frame.jpg"
    with open(path, "rb") as f:
        data = f.read()

    with safereel.Client() as client:  # reads SAFEREEL_API_KEY
        result = client.check_image(data, "image/jpeg")

    print(f"id={result.id} verdict={result.verdict} "
          f"confidence={result.confidence} cached={result.cached} "
          f"({result.processing_ms}ms)")


if __name__ == "__main__":
    main()
