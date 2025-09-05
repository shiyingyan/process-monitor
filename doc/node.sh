#! /bin/sh

namespace=shiyanshi
pod_name=data-service-86d4fd6cb6-2fdmc

# 获取所在主机,container_id
r=$(kubectl -n ${namespace} get pod ${pod_name} -o=jsonpath='{.spec.nodeName} {.status.containerStatuses[0].containerID}')
echo $r

node_id=$(echo $r | awk '{print $1}')
container_id=$(echo $r | awk '{print $2}' | awk -F '://' '{print $2}')

echo $node_id
echo $container_id

# 获取进程id
docker inspect -f '{{.State.Pid}}' ${container_id}