# guoxin-outsourcing

国芯超高纯（江苏）材料有限公司 **委外管理平台 + 微信小程序**（委外加工批次、生产订单、工序跟踪、PDF 订单导入、材料扫码拍照与工艺跟踪记录表）。编码规范与开发禁区请先读 `AGENTS.md`；本文件记录系统架构、模块路由、权限存储与运维命令。

## 产品模块与路由

单平台无左栏、内容区全宽布局；管理员可从右上角账户菜单进入凭据配置和用户管理。

| 模块 | 路由（hash） | 页面与默认行为 |
| --- | --- | --- |
| 委外管理 `outsourcing` | `#/outsourcing` | 委外进度（批次漏斗、生产订单、工序配置与 PDF 导入） |
| 委外管理 `outsourcing` | `#/outsourcing/ingots` | 加工跟踪（按材料编号全链路溯源、分派工厂、照片履历与工艺记录表） |
| 管理员 | `#/credentials` | 凭据配置（DeepSeek 模型与密钥） |
| 管理员 | `#/users` | 用户管理 |
| 账号 | `#/account`、`#/login` | 我的账号、登录 |

路由定义见 `frontend/src/router/index.js`，布局见 `frontend/src/App.vue`。`miniprogram/` 为工人委外扫码上传微信小程序（扫码、材料、上传与管理员审核页，接口基址见 `miniprogram/config.js`，勿写入 AppSecret）。

## 权限与登录安全

- **角色与权限**：管理员、业务人员、只读用户三级角色；业务模块为委外管理（`outsourcing`）。管理员拥有全部权限；工序管理员编辑、凭据配置与用户管理须校验管理员角色；只读用户不可写。
- **独立管理员与会话**：初始管理员通过根目录 `linux_env.sh` 中的 `OUTSOURCING_ADMIN_USERNAME` / `OUTSOURCING_ADMIN_PASSWORD` 初始化。会话与 CSRF Cookie 保持 `sessionid` / `csrftoken` 以兼容微信小程序。
- **匿名例外**：仅开放登录、初始化，以及 `GET/POST /api/outsourcing/public-photo-upload/`（凭随机材料固定码读取最小工序摘要并上传照片，工序与当前分派工厂由后端校验；不得开放工作台、原图下载、AI 或管理接口）。
- **验证码与限流**：网页登录与小程序管理员登录须先调 `GET /api/auth/captcha/` 获取 5 分钟一次性 PNG 验证码，再调 `POST /api/auth/login/`。`/admin/login/` 统一跳转网页登录页。限流计数持久化在数据库：每 IP 每 60 秒最多 10 次登录、30 次取图；每账号每 15 分钟最多 10 次密码尝试（登录成功清零），超限返回 `429` 与 `Retry-After`。仅信任本机代理覆盖的 `X-Real-IP`。

## 目录结构

```text
backend/apps/accounts/                登录、验证码、用户与角色权限
backend/apps/outsourcing/orders/      生产订单与批次管理（完全独立，无外部合同外键）
backend/apps/outsourcing/processing/  工序配置、状态流转与加工记录
backend/apps/outsourcing/photos/      材料二维码公开上传与照片管理
backend/apps/outsourcing/pdf_import/  PDF 订单解析与异步导入任务
backend/apps/outsourcing/reports/     工作台统计与可打印工艺跟踪记录表
backend/apps/outsourcing/credentials.py DeepSeek 凭据掩码展示与写回
backend/common/                       凭据读写、COS 存储、DeepSeek 客户端
frontend/src/features/accounts/       登录、我的账号、用户管理页面
frontend/src/features/outsourcing/    委外进度、加工跟踪、PDF 导入、记录表与凭据页面
miniprogram/                          委外扫码上传微信小程序
tools/                                进程启停与 Redis / Celery 调度脚本
```

总路由挂载见 `backend/guoxin_plat/urls.py`（`/api/outsourcing/`、`/api/credentials/`、`/api/ai/model/`、`/api/auth/`、`/media/`）。

## 环境配置与 COS 存储

- **环境变量**：首次部署执行 `cp linux_env.example.sh linux_env.sh` 并填写真实配置：
  - 初始管理员：`OUTSOURCING_ADMIN_USERNAME`、`OUTSOURCING_ADMIN_PASSWORD`
  - DeepSeek：`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`
  - 独立 COS 私有桶：`SecretId`、`SecretKey`、`COS_REGION`、`COS_BUCKET`、可选 `COS_DOMAIN`（仅访问 `outsourcing/` 与 `quality_documents/`）
  - 独立 Redis 库：`CELERY_BROKER_URL`（默认 DB `2`）、`CELERY_RESULT_BACKEND`（默认 DB `3`）
- **COS 私有桶访问**：数据库仅存对象路径；浏览器访问 `/media/` 时由后端校验登录、模块权限及任务归属，通过 STS 签发最长 5 分钟的只读临时链接并 `302` 跳转。工艺记录表 HTML 导出由服务端读取图片内嵌以支持离线打印。备份时停服务复制 `backend/db.sqlite3` 与 `linux_env.sh`，附件在 COS 侧管理。

## 后台任务

- **进程拓扑**：Redis 监听 `127.0.0.1:6379`（本平台默认使用 DB `2`/`3`，与合同台账 DB `0`/`1` 隔离）。Celery 拆分为 `celery-pdf`（`pdf_import` 队列，`--pool=threads -c 1`）与独立 `celery-beat` 进程。

## 启动、重启与测试

启动脚本会自动 `source linux_env.sh`。Django 仅监听 `127.0.0.1:8001`（Vite 开发端口 `127.0.0.1:5174`），由本机 Nginx 反向代理对外提供服务；无界面运行时可加 `GUOXIN_PLAT_NO_BROWSER=1`。

```bash
./setup.sh                         # 首次安装 Python / Node 依赖并初始化数据库
./run.sh                           # 优先复用 frontend/dist，迁移数据库并后台启动网站（127.0.0.1:8001）
./run.sh --build                   # 强制重新编译前端并启动
./run.sh restart [--build]         # 重启网站（若 Celery 调度进程在运行则自动同步重启）
./run.sh status                    # 查看网站运行状态
./run.sh stop                      # 仅停止网站进程

./tools/start_scheduler.sh         # 启动（或检查）Redis 与 Celery pdf worker / beat
./tools/start_scheduler.sh restart # 重启 Celery 调度进程以加载新代码或新凭据
./tools/start_scheduler.sh status  # 查看 Redis 与 Celery 各进程状态
./tools/start_scheduler.sh stop    # 仅停止调度进程

./tools/stop.sh                    # 停止本项目管理的全部进程
```

测试与构建验证：

```bash
# 前端与小程序单元测试（Node >= 18.16）
node --test frontend/tests/*.test.js
node --test miniprogram/tests/*.test.cjs

# 前端生产构建（更新 frontend/dist）
npm --prefix frontend run build

# 后端系统检查与单元测试
backend/.venv/bin/python backend/manage.py check
backend/.venv/bin/python backend/manage.py test apps.accounts apps.outsourcing
```
