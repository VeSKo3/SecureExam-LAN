"""Open the student app with the connection details filled in."""
import argparse
from pathlib import Path
import runpy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="Teacher server IPv4 address or certificate DNS name")
    parser.add_argument("student_id")
    parser.add_argument("--port", type=int, default=8085)
    parser.add_argument("--certificate", default="", help="Public teacher certificate (.pem)")
    args = parser.parse_args()
    student_app = Path(__file__).resolve().parent.parent / "student-side" / "student_login.py"
    launch = runpy.run_path(str(student_app))["launch_gui"]
    launch(args.host, args.port, args.student_id, args.certificate)


if __name__ == "__main__":
    main()
