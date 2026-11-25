# Sandbox image for .NET repositories (network "none", read-only rootfs, UID 1000).
# NuGet packages come from the profile's dependency step (dotnet restore behind the package proxy, cached per
# project; docs/OPERATIONS.md section 11) or from a derived image. NUGET_PACKAGES is moved into the workspace then.
FROM mcr.microsoft.com/dotnet/sdk:8.0
RUN groupadd -g 1000 sandbox && useradd -u 1000 -g 1000 -M -d /tmp/home -s /usr/sbin/nologin sandbox
ENV HOME=/tmp/home DOTNET_CLI_HOME=/tmp/home DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 NUGET_PACKAGES=/tmp/nuget
USER 1000:1000
WORKDIR /workspace
