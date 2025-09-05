#!/bin/sh

repository=harbor.newerabc.com:8443

project=$1
if [ -z "$project" ]; then
    echo "请输入项目名称"
    exit 1
fi

docker images |grep "<none>" | awk '{print $3}'|xargs docker rmi
mvn clean package -DskipTests

docker build -t $repository/$project/process-monitor:latest .
docker push $repository/$project/process-monitor:latest
