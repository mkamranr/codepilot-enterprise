# Sandbox image for Java repositories (network "none", read-only rootfs, UID 1000).
# Allowed commands run Maven/Gradle in offline mode. Dependencies come from the profile's dependency step
# (mvn dependency:go-offline behind the package proxy, cached per project; docs/OPERATIONS.md section 11), or from
# /opt/m2 pre-populated in a derived image.
FROM maven:3.9-eclipse-temurin-21
RUN groupadd -g 1000 sandbox 2>/dev/null || true \
    && (useradd -u 1000 -g 1000 -M -d /tmp/home -s /usr/sbin/nologin sandbox 2>/dev/null || true) \
    && mkdir -p /opt/m2 && chown 1000:1000 /opt/m2
ENV HOME=/tmp/home MAVEN_CONFIG=/tmp/home/.m2 MAVEN_OPTS="-Dmaven.repo.local=/opt/m2" GRADLE_USER_HOME=/tmp/gradle
USER 1000:1000
WORKDIR /workspace
