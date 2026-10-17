plugins { kotlin("jvm") }
kotlin { jvmToolchain(17) }
dependencies { implementation("com.google.code.gson:gson:2.11.0") }
tasks.register<JavaExec>("coreCheck") {
    dependsOn("testClasses")
    classpath = sourceSets["test"].runtimeClasspath
    mainClass.set("cn.robotnav.core.CoreChecksKt")
    workingDir = rootProject.projectDir
}
tasks.named("check") { dependsOn("coreCheck") }
