

set project=%1
if "%project%"=="" (
    echo "请输入项目名称"
    exit /b 1
)

echo project: %project%

set repository=harbor.newerabc.com:8443

docker build -t %repository%/%project%/process-monitor:latest . && docker push %repository%/%project%/process-monitor:latest

docker image prune --filter "dangling=true" -f