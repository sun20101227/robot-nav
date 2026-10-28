from glob import glob
from setuptools import setup

package_name = "yachiyo_bringup"
setup(
    name=package_name, version="0.1.0", packages=[package_name],
    data_files=[("share/ament_index/resource_index/packages", ["resource/" + package_name]),
                ("share/" + package_name, ["package.xml"]),
                ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
                ("share/" + package_name + "/config", glob("config/*.yaml")),
                ("share/" + package_name + "/behavior_trees", glob("behavior_trees/*.xml")),
                ("share/" + package_name + "/worlds", glob("worlds/*.sdf"))],
    install_requires=["setuptools"], zip_safe=True, license="Proprietary",
    description="Launch files and parameters for simulation and the real robot",
)
