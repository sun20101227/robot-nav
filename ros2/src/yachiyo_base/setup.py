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
    description="RoboMaster EP base driver and safety state machine for the Nav2 stack",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={"console_scripts": ["robomaster_base = yachiyo_base.rm_base_node:main",
                                     "sonar_ranges = yachiyo_base.sim_adapters:sonar_main",
                                     "cmd_vel_unstamp = yachiyo_base.sim_adapters:unstamp_main",
                                     "ld19 = yachiyo_base.ld19_node:main"]},
)
