from setuptools import setup

package_name = "yachiyo_description"
setup(
    name=package_name, version="0.1.0", packages=[package_name],
    data_files=[("share/ament_index/resource_index/packages", ["resource/" + package_name]),
                ("share/" + package_name, ["package.xml"]),
                ("share/" + package_name + "/urdf", ["urdf/yachiyo.urdf.xacro"])],
    install_requires=["setuptools"], zip_safe=True, license="Proprietary",
    description="URDF of the four-wheel skid-steer validation chassis",
)
