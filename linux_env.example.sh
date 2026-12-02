# 国芯超高纯 · 委外管理平台环境变量模板
# 首次运行 run.sh 会自动复制为 linux_env.sh，请填写真实配置后启动。

# 委外管理平台独立初始管理员账号（与合同台账平台分开）
export OUTSOURCING_ADMIN_USERNAME=""
export OUTSOURCING_ADMIN_PASSWORD=""

# 独立 COS 存储桶（与合同台账平台分开）
export SecretId=""
export SecretKey=""
export COS_REGION="ap-shanghai"
export COS_BUCKET=""
export COS_DOMAIN=""


# DeepSeek 模型配置
export DEEPSEEK_API_KEY=""
export DEEPSEEK_BASE_URL=""
export DEEPSEEK_MODEL=""

# 独立 Redis 库（委外管理平台固定使用 DB 2/3，避免与合同台账 DB 0/1 冲突）
export CELERY_BROKER_URL="redis://127.0.0.1:6379/2"
export CELERY_RESULT_BACKEND="redis://127.0.0.1:6379/3"
