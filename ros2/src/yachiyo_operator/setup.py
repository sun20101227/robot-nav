from glob import glob
import os

from setuptools import setup

package_name = "yachiyo_operator"
setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[("share/ament_index/resource_index/packages", ["resource/" + package_name]),
                ("share/" + package_name, ["package.xml"]),
                ("share/" + package_name + "/web", [f for f in glob("web/*") if os.path.isfile(f)]),
                ("share/" + package_name + "/web/vendor", glob("web/vendor/*"))],
    install_requires=["setuptools"],
    zip_safe=True,
    description="Operator gateway (leases, pairing, phone pages) for the Nav2 stack",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={"console_scripts": ["operator_gateway = yachiyo_operator.gateway_node:main"]},
)
