from glob import glob

from setuptools import setup

package_name = "yachiyo_operator"
setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[("share/ament_index/resource_index/packages", ["resource/" + package_name]),
                ("share/" + package_name, ["package.xml"]),
                ("share/" + package_name + "/web", glob("web/*.*")),
                # Self-hosted third-party UI; glob("web/*") does not recurse.
                ("share/" + package_name + "/web/vendor",
                 glob("web/vendor/*.css") + glob("web/vendor/*.js") + glob("web/vendor/*.mjs") + glob("web/vendor/*.md")),
                ("share/" + package_name + "/web/vendor/fonts", glob("web/vendor/fonts/*")),
                ("share/" + package_name + "/web/vendor/images", glob("web/vendor/images/*")),
                ("share/" + package_name + "/web/vendor/licenses", glob("web/vendor/licenses/*"))],
    install_requires=["setuptools"],
    zip_safe=True,
    description="Operator gateway (leases, pairing, phone pages) for the Nav2 stack",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={"console_scripts": ["operator_gateway = yachiyo_operator.gateway_node:main"]},
)
