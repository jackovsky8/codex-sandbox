#!/usr/bin/env bash
set -eo pipefail
curl -fsSL --retry 3 'https://get.sdkman.io?ci=true' -o /tmp/sdk-install
bash /tmp/sdk-install
rm /tmp/sdk-install
cd "$SDKMAN_DIR/candidates"
mkdir -p java maven gradle
for major in 17 21; do
    ln -s "/usr/lib/jvm/java-$major-openjdk-$(dpkg --print-architecture)" "java/$major-local"
done
ln -s /usr/share/maven maven/3.8.7-local
curl -fsSL --retry 3 https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.9/apache-maven-3.9.9-bin.tar.gz | tar xz -C maven
mv maven/apache-maven-3.9.9 maven/3.9.9
for version in 8.14.3 9.2.1; do
    url="https://downloads.gradle.org/distributions/gradle-$version-bin.zip"
    curl -fsSL --retry 3 "$url" -o /tmp/gradle.zip
    echo "$(curl -fsSL --retry 3 "$url.sha256")  /tmp/gradle.zip" | sha256sum -c -
    unzip -q /tmp/gradle.zip -d gradle
    mv "gradle/gradle-$version" "gradle/$version"
    rm /tmp/gradle.zip
done
ln -s 21-local java/current
ln -s 3.9.9 maven/current
ln -s 8.14.3 gradle/current
mkdir -p "$NVM_DIR"
curl -fsSL --retry 3 https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.4/nvm.sh -o "$NVM_DIR/nvm.sh"
source "$NVM_DIR/nvm.sh" --no-use
nvm install 24.15.0
nvm install 22.22.3
nvm alias default 22.22.3
nvm cache clear
uv python install 3.13
uv venv --python 3.13 /opt/python313
uv pip install --python /opt/python313/bin/python PyYAML==6.0.3
