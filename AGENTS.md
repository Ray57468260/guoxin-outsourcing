# AGENTS.md

面向 `guoxin-outsourcing`（委外管理平台 + 微信小程序）的编码约定。改代码前先读这一份；系统入口、路由与运维命令见 `README.md`。两处不一致时，以本文件和当前代码为准。

## 沟通与工作方式

- 对用户用**简体中文**。
- **不要主动 git commit / push**，除非用户明确要求。
- 只做被要求的事。不发明功能、不顺手大重构、不改无关文件。
- **奥卡姆剃刀原则：如无必要，勿增实体。** 优先使用现有字段、模型、接口和处理流程完成需求；不要擅自增加兜底、兼容逻辑或抽象层，不要为了一个简单字段新增整个 model 和一整套 CRUD 接口。新增实体或逻辑必须有当前需求的明确依据，不为假设中的未来需求预先设计。
- 清理死代码可以，但**不要删**测试、`README.md` 或手工调试仍在用的公共 API。
- 改 UI、布局、路由或客户端状态后，必须在浏览器里把相关流程点一遍；没有浏览器工具时用测试或 curl，并说明未验证的部分。
- 目标环境是 **Linux 本机/内网**。脚本用 bash，路径用 `/`，后台进程写 pid 文件，不要写 PowerShell 或 `.bat`。

## 项目边界与禁区

- 本仓库仅负责**委外管理平台与微信小程序**，数据库（`backend/db.sqlite3`）、COS 桶（仅 `outsourcing/` 与 `quality_documents/`）、Redis DB（默认 `2/3`）和管理员账号均与其他平台完全独立，严禁引入合同台账或泛微 OA 代码与依赖，不得重新引入 `ProductionOrder.source_contract` 外键。
- 公司文案固定为「国芯超高纯（江苏）材料有限公司」。
- 会话登录与管理员／业务人员／只读用户三级权限；默认接口使用 `BusinessPermission`，用户管理、凭据配置和工序管理员编辑须校验管理员角色。新增接口和附件入口不可绕过后端权限，匿名仅可访问登录、初始化，以及**材料固定二维码照片入口**（凭随机材料码读取最小工序摘要并提交照片，工序与分派工厂由后端校验；不得开放工作台、原图下载、AI 或管理接口）。
- 页面无左栏、内容区全宽；管理入口保留在右上角账户菜单。网页拍照上传独立页已移除，工人扫码上传统一使用微信小程序（`miniprogram/`）。
- 委外围绕订单、工序和加工记录；加工厂直接保存名称，不维护加工厂库或供应商能力，不使用 `factory_id`，不保留旧库关联兼容逻辑。
- 未使用的产品、客户、供应商、仓库、工序档案、外协价格库及配套旧单据、库存、账款模块已移除，不再新增维护入口或重新引入依赖。

## 技术栈

| 层 | 约定 |
| --- | --- |
| 前端 | Vue 3 `<script setup>`、纯 JS（不要上 TypeScript）、Vue Router **hash**、Vite（生产 `base: '/static/'`） |
| UI | Element Plus，`locale: zhCn`，全局 `size: 'small'` |
| 小程序 | 原生微信小程序（`miniprogram/`），依赖后端 `sessionid` / `csrftoken` Cookie，修改认证逻辑时须同步验证 `miniprogram/tests/*.test.cjs` |
| 任务 | Redis、Celery；`celery-pdf` **与** `celery-beat` **两个进程**；**禁止**把 `--beat` 合进 worker；worker 用 `--pool=threads`（PyMuPDF 导入后不再 fork） |
| 包版本 | 跟现有 `frontend/package.json`、`backend/requirements.txt` 钉死的版本，不要无故升级 |

前端走 `/api`（`frontend/src/api/client.js`）。生产由 Django 托管已构建的 `frontend/dist`（改动前端源码后须同步执行 `npm --prefix frontend run build` 更新 `frontend/dist`）。

## 密钥与凭据

- 配置只维护一个来源：部署值放环境变量，依赖版本以依赖文件为准，业务参数引用现有配置或常量。本文件不重复维护地址、端口、模型清单、版本号和参数数值；不要添加硬编码兜底、重复别名或无必要的配置封装与缓存。
- 初始管理员（`OUTSOURCING_ADMIN_USERNAME`、`OUTSOURCING_ADMIN_PASSWORD`）、DeepSeek（`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`）、COS 与 Redis 配置统一写在项目根目录 `linux_env.sh`。启动前 `source linux_env.sh`，业务代码只读取进程环境变量。DeepSeek API 地址和模型必须显式配置，不提供兜底值；缺失时显示未配置，调用时报错。凭据页保存时写回这个文件并更新当前进程，页面只显示掩码。
- 不使用凭据 JSON 文件或其他凭据副本。修改凭据后，其他已运行的网站或 Celery 进程需重启以重新导入环境变量。
- **禁止**把真实密钥、管理员密码或小程序 AppSecret 写进源码、示例模板、启动脚本、测试夹具、截图或聊天记录。不要写系统级 `/etc/environment`。
- DeepSeek 当前模型以环境变量 `DEEPSEEK_MODEL` 为准。可选模型由后端统一提供，前端直接展示；更新时核对官方文档和 `/models`，不在文档或前端复制模型清单及旧名映射。

## 前端代码风格

- 文案、按钮、占位符、`ElMessage` 全部中文。错误用 `apiErrorMessage(error, '……失败。')` + `useUi().notify`。
- 列表页保持统一交互：
  - **可点击文本**用 `el-link` + `class="table-link"`（`underline="hover"`，不要加粗）。
  - **操作**用真实 `el-button`，放在 `div.table-actions` 里。
- 数据列表表格：`class="table-mini" size="small" stripe`，**不要** `border`。表头/单元格居中已由全局样式处理。表单/预览里的编辑表可以保留 `border`。
- 按钮与皮肤保持干净风格（`var(--radius-control)` 6px 圆角，表格内操作按钮 4px 圆角）；Element Plus 样式覆盖放在 `frontend/src/styles/element-plus.css`，通过 `:root body` 作用域提升优先级，禁止堆砌 `!important`。
- 跨页面共用逻辑放 `frontend/src/composables/`（如 `useUi`、`useAuth`）。业务页面、组件、状态和纯函数分别放入 `frontend/src/features/outsourcing/{views,components,composables,utils}/`。不要引入新的 UI 库、不要上 Pinia，除非用户要求。

### 委外管理界面与响应式性能约束

- **精简文案与操作规范**：界面设计须符合直觉，禁止堆砌层级徽章、长篇操作提示或重复按钮。委外批次、工序列表与材料表格的操作按钮统一归入独立的 `操作` 列；订单入口默认展示 `查看订单`（打开弹窗默认为只读查看态，点击 `编辑订单` 后才进入编辑态），配置工序要求在工序卡片内直接内联展开编辑，不使用嵌套 Dialog。
- **加工过程配图与记录表内嵌缩略图**：工序列表和加工跟踪表内嵌「过程配图」列展示缩略图（支持点击预览原图）；工艺跟踪记录表（弹窗及可打印 HTML 下载）将附件图片缩略图作为 `<table>` 内部行的一部分，下载 HTML 内嵌图片以支持离线打印与查看原图。
- **响应式联动与展开表格性能**：
  - 对表格与筛选联动按最小业务依赖拆分 computed 签名（参考 `frontend/src/features/outsourcing/utils/outsourcingSignature.js` 的 `buildRowsValueHash(rows, keys)`），只序列化实际依赖的字段，禁止跨组件 `deep: true` 监听整棵数据树或因无关字段刷新重置页码、替换展开状态引用。
  - 仅用于展示的行级派生数据（工序照片列表、`preview-src-list` URL 数组、日期文案、状态标签、材料明细映射）必须通过与展开状态解耦的 `computed` Map 预计算并缓存，**严禁**在模板 `v-for` 渲染期直接调用高开销遍历函数或每次 render 生成新数组引用。
  - `el-table` 的 `type="expand"` 展开槽内必须使用 `v-if="expandedSet.has(row.id)"` 惰性挂载；展开区内部优先使用原生轻量 `<dl>` CSS Grid 代替重型 `el-descriptions`，所有弹窗组件（Dialog）必须使用 `v-if` 按需懒挂载。
  - 路由视图统一使用动态 `() => import(...)` 按需加载，构建时将 `element-plus` 独立分包。

## 后端代码风格

- Python 用双引号、Django 习惯命名。委外管理放 `backend/apps/outsourcing/`，按业务域组织子目录：`orders/`、`processing/`、`photos/`、`pdf_import/`、`reports/`；禁止把业务模块平铺在应用根目录，不使用 `service.py`、`services.py`、`services/` 或 `_service` 别名。
- API 错误统一 `{"detail": "中文说明"}`。用户能感知的异常不要只打日志。
- PDF 订单导入使用 PyMuPDF 与 Celery `pdf_import` 队列。
- 新增或修改接口时同步补对应应用的 `tests/test_*.py`。跑：

  `backend/.venv/bin/python backend/manage.py test apps.accounts apps.outsourcing`

## 目录与生成物

不要提交：`backend/.venv/`、`backend/db.sqlite3`、`backend/media/`、`backend/run/`、`backend/logs/`、`backend/.django-secret-key`、`celerybeat-schedule*`、`tools/redis/`、`*.rdb`、`frontend/node_modules/`、`linux_env.sh`。`frontend/dist/` 可按部署需要随仓库提交。

## 验证清单（改完对照）

- 后端相关测试通过（`manage.py check` 与 `manage.py test apps.accounts apps.outsourcing`）。
- UI 改动：中文文案、`small` 尺寸、列表无框线、链接不加粗、企业 6px 圆角按钮、`element-plus.css` 无 `!important` 泛滥；委外表格操作归入操作列、订单默认查看态、工序要求内联编辑、过程配图与记录表内嵌缩略图正常；展开二级表格无全量重算与预挂载卡顿。
- 执行前端与小程序单元测试 `node --test frontend/tests/*.test.js`、`node --test miniprogram/tests/*.test.cjs` 及前端构建 `npm --prefix frontend run build`。
- 未把真实密钥或小程序 AppSecret 写入仓库；未把 Celery worker 与 beat 合成单进程，也未改回 `--pool=solo` 或 prefork。
