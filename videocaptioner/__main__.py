"""Allow running as: python -m videocaptioner"""

import sys
from multiprocessing import freeze_support

if __name__ == "__main__":
    freeze_support()
    from videocaptioner.cli.main import main

    sys.exit(main())
