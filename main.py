from app.common.paths import ensure_project_dirs
from app.gui.app import launch_app


def main() -> None:
    ensure_project_dirs()
    launch_app()


if __name__ == "__main__":
    main()
