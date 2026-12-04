# guoxin-outsourcing

国芯超高纯（江苏）材料有限公司 **委外管理平台 + 微信小程序**，用来管理委外加工批次、生产订单、工序跟踪、PDF 订单导入、工人扫码拍照和工艺跟踪记录表。

> 改代码前请先看 `AGENTS.md`（编码约定与禁区）；本文件记录服务器操作、部署方式与项目结构。

## 服务器登录与日常维护

出于安全考虑，这套服务**不用 `root` 直接跑**，代码、虚拟环境和日志全部放在普通用户 `user00` 的目录（`/home/user00/guoxin-outsourcing`）下。

**SSH 用 `root` 连上机器后，第一件事先切到 `user00`：**

```bash
su - user00
cd ~/guoxin-outsourcing
```

> 切记不要直接用 `root` 在项目目录里执行 `git pull`、`setup.sh` 或 `run.sh`，否则新生成的文件属主会变成 `root`，导致后面切回 `user00` 启动报错。
> 只有在装系统级软件（如 `dnf` 装包）或新机器首次给 Nginx 放开 80 端口权限时才需要用 `root`：
> ```bash
> setcap 'cap_net_bind_service=+ep' "$(command -v nginx)"
> ```
> 授权过一次之后，`user00` 平时跑 `bash run.sh` 就能直接重启 Nginx，不需要 `sudo`。

### 平时最常用的命令（在 `user00` 下执行）

```bash
# 1. 拉取最新代码并重启网站 + Nginx（若改了后台任务也会自动同步重启 Celery）
git pull
bash run.sh restart

# 2. 查看网站和后台任务有没有在跑
bash run.sh status
bash tools/start_scheduler.sh status

# 3. 启动 / 重启 PDF 识别后台任务（Celery + Redis）
bash tools/start_scheduler.sh restart

# 4. 停止全部服务（网站 + Celery）
bash tools/stop.sh

# 5. 查看报错日志
tail -n 100 backend/logs/web.log
```

## 首次部署步骤（新机器）

1. 在 `root` 下确认已装好 Python 3.11+、Node.js 20+ 和 Nginx，并给 Nginx 放开 80 端口权限（`setcap 'cap_net_bind_service=+ep' "$(command -v nginx)"`）。
2. 切到 `user00`（`su - user00`），进入项目目录并准备环境变量：
   ```bash
   cp linux_env.example.sh linux_env.sh
   ```
   编辑 `linux_env.sh`，填好：
   - 委外独立的初始管理员：`OUTSOURCING_ADMIN_USERNAME`、`OUTSOURCING_ADMIN_PASSWORD`
   - 独立 COS 私有桶：`SecretId`、`SecretKey`、`COS_REGION`、`COS_BUCKET`（可选 `COS_DOMAIN`）
   - DeepSeek 配置：`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`
   - Redis 库：`CELERY_BROKER_URL`（默认 DB `2`）、`CELERY_RESULT_BACKEND`（默认 DB `3`）
3. 安装依赖并启动：
   ```bash
   bash setup.sh                        # 建虚拟环境、装前后端依赖、建库、装 Redis/Nginx
   bash run.sh                          # 迁移数据库、初始化管理员、启动网站（8001）并启动 Nginx（80）
   bash tools/start_scheduler.sh start  # 启动 PDF 识别后台队列（celery-pdf + celery-beat）
   ```

> 仓库里已经带了构建好的 `frontend/dist`，平时 `bash run.sh` 会直接复用；只有改了前端代码才需要加 `--build`（`bash run.sh restart --build`）。
> 如果要修改已有管理员密码：`backend/.venv/bin/python backend/manage.py changepassword <用户名>`。

## 页面功能与路由

页面无左侧边栏、内容区全宽；管理员点右上角账户菜单可进「凭据配置」和「用户管理」。

| 模块 | 路由（hash） | 说明 |
| --- | --- | --- |
| 委外管理 `outsourcing` | `#/outsourcing` | 委外进度（批次漏斗、生产订单、工序配置、PDF 导入） |
| 委外管理 `outsourcing` | `#/outsourcing/ingots` | 加工跟踪（按材料编号看工序进度、分派工厂、照片履历、工艺记录表） |
| 管理员 | `#/credentials` | 凭据配置（DeepSeek 模型与密钥） |
| 管理员 | `#/users` | 用户管理 |
| 账号 | `#/account`、`#/login` | 我的账号、登录 |

路由见 `frontend/src/router/index.js`，布局见 `frontend/src/App.vue`。`miniprogram/` 是工人扫码传图的微信小程序（接口地址在 `miniprogram/config.js`，不要把 AppSecret 写进代码）。

## 权限、安全与附件存储

- **三级角色**：管理员、业务人员、只读用户。工序管理员编辑、凭据配置和用户管理仅限管理员；只读用户不能修改数据。
- **登录保护**：网页和小程序管理员登录都必须先取一次性图形验证码（`GET /api/auth/captcha/`，5 分钟有效），并带数据库级防暴力破解限流（单 IP 每分钟最多 10 次登录，单账号每 15 分钟最多 10 次试错）。
- **扫码拍照例外**：工人扫码传图走 `GET/POST /api/outsourcing/public-photo-upload/`，凭随机材料码校验工序与分派工厂，不开放其他任何匿名接口。
- **会话 Cookie**：保持 Django 默认的 `sessionid` / `csrftoken`，以兼容微信小程序。
- **COS 私有桶**：数据库里只存相对路径（`outsourcing/`、`quality_documents/`、`pdf_import_jobs/`）。访问 `/media/` 时由后端鉴权后签发 5 分钟临时链接跳转；导出可打印工艺记录表 HTML 时会由服务端内嵌图片，支持离线打印。
- **备份方法**：停服务后备份 `backend/db.sqlite3` 和 `linux_env.sh` 即可，图片附件都在腾讯云 COS 里。

## 目录结构

```text
backend/apps/accounts/                  登录、验证码、用户与角色权限
backend/apps/outsourcing/orders/        生产订单与批次管理（与合同台账完全独立）
backend/apps/outsourcing/processing/    工序配置、状态流转与加工记录
backend/apps/outsourcing/photos/        材料二维码公开上传与照片管理
backend/apps/outsourcing/pdf_import/    PDF 订单解析与异步导入任务
backend/apps/outsourcing/reports/       工作台统计与可打印工艺跟踪记录表
backend/apps/outsourcing/credentials.py DeepSeek 凭据掩码展示与写回
backend/common/                         凭据读写、COS 存储、DeepSeek 客户端
frontend/src/features/accounts/         登录、我的账号、用户管理页面
frontend/src/features/outsourcing/      委外进度、加工跟踪、PDF 导入、记录表与凭据页面
miniprogram/                            委外扫码上传微信小程序
tools/                                  进程启停、Nginx 与 Redis/Celery 调度脚本
```

## 后台任务与端口一览

- **Django Web**：监听 `127.0.0.1:8001`（开发模式 Vite 用 `5174`）
- **Nginx**：默认监听 `0.0.0.0:80` 转发到 `127.0.0.1:8001`（配置自动生成在 `tools/nginx/nginx.conf`）
- **Redis**：监听 `127.0.0.1:6379`，委外平台固定用 DB `2`（Broker）和 DB `3`（Result Backend）
- **Celery**：`celery-pdf`（`pdf_import` 队列，`--pool=threads -c 1`）+ 独立的 `celery-beat` 进程

## 开发自测命令

```bash
# 前端与小程序单元测试（Node >= 18.16）
node --test frontend/tests/*.test.js
node --test miniprogram/tests/*.test.cjs

# 重新构建前端产物（更新 frontend/dist）
npm --prefix frontend run build

# 后端检查与单元测试
backend/.venv/bin/python backend/manage.py check
backend/.venv/bin/python backend/manage.py test apps.accounts apps.outsourcing
```
