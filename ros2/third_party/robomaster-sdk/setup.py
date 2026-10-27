from setuptools import find_packages, setup

setup(
    name="robomaster",
    version="0.1.1.68",
    description="DJI RoboMaster Python SDK (vendored; aarch64-patched media stub)",
    author="EDU SDK TEAM",
    license="Apache License, Version 2.0",
    package_dir={"": "src"},
    packages=find_packages("src"),
    package_data={"robomaster": ["LICENSE.txt"]},
    install_requires=[
        "numpy>=1.18",
        "netaddr>=0.8",
        "netifaces>=0.10",
    ],
    zip_safe=True,
)
