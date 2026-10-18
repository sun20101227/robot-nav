from setuptools import setup

package_name = "yachiyo_base"
setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[("share/ament_index/resource_index/packages", ["resource/" + package_name]),
                ("share/" + package_name, ["package.xml"])],
    install_requires=["setuptools"],
    zip_safe=True,
    description="ESP32 bridge (protocol v2) for the Nav2 stack",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={"console_scripts": ["esp32_bridge = yachiyo_base.bridge_node:main",
                                     "sonar_ranges = yachiyo_base.sim_adapters:sonar_main",
                                     "cmd_vel_unstamp = yachiyo_base.sim_adapters:unstamp_main",
                                     "ld19 = yachiyo_base.ld19_node:main"]},
)
