from setuptools import setup

APP = ["app.py"]
DATA_FILES = ["index.html"]
OPTIONS = {
    "argv_emulation": False,
    "packages": ["server"],
    "includes": ["server"],
    "plist": {
        "CFBundleName": "Brew Desk",
        "CFBundleDisplayName": "Brew Desk",
        "CFBundleIdentifier": "local.brewdesk.app",
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
    },
}

setup(
    name="Brew Desk",
    version="1.0",
    description="Local web dashboard for Homebrew",
    app=APP,
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
