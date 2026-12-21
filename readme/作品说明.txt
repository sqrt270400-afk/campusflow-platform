校园潮汐预测与智能调度平台 V1.0（简称：CampusFlow）部署与运行说明文档

本软件提供绿色便携与标准开发两种运行形态。在 Windows 64 位环境下无需额外部署数据库服务，双击 readme 目录下的“一键启动.bat”即可启动后端服务并打开平台工作台。


一、环境依赖与目录结构说明

1. 交付结构
（1）project/runtime/python：Python 3.13.0 嵌入式运行时环境。
（2）project/runtime/packages：后端运行依赖包安装目录（FastAPI、Uvicorn、Pydantic、Pillow 等）。
（3）project/frontend/dist：前端生产构建静态资源目录，由后端 ASGI 服务统一托管。
（4）project/backend/app：后端核心业务源码，涵盖会话鉴权、站点台账、潮汐预测、调度评估、八状态工单、智能决策引擎、视觉特征检测、仿真回放与统计审计模块。
（5）project/frontend/src：前端 Vue 3 + TypeScript 核心业务源码。
（6）project/backend/data：SQLite 嵌入式业务数据库及授权文件存储目录。

2. 运行硬件与系统要求
操作系统：Windows 10 / Windows 11（64 位）或 Linux（Ubuntu 22.04 LTS 及以上）。
浏览器：Microsoft Edge、Google Chrome 等现代浏览器。
硬件配置：x86_64 双核及以上处理器，内存建议 4 GB 及以上，可用磁盘空间 2 GB 及以上。


二、部署与启动步骤

1. 快速启动
第一步：将工程目录完整拷贝至本地磁盘路径。
第二步：双击 readme 文件夹下的“一键启动.bat”。
第三步：启动脚本完成运行环境自检后拉起本地服务（默认监听 http://127.0.0.1:8000），健康检查通过后自动打开浏览器进入登录页面。
第四步：选择对应业务角色账号并输入管理员配置的访问口令登录系统。

2. 系统内置业务角色
（1）admin（ADM）：系统管理员，负责全局调度参数、站点容量阈值配置与回放数据清理。
（2）dispatcher（DISP）：交通调度员，负责全校态势监控、调度建议审批、人工调拨派单与盘点更正。
（3）algorithm（AI）：算法数据管理员，负责多窗口潮汐预测生成、真值误差评估与视觉观测计数校准。
（4）operator（OPS）：站点运维人员，负责接收指派工单、现场车辆调拨执行与凭证提交。
（5）acceptor（ACC）：值班验收人员，负责调拨工单独立核验与台账幂等入账确认。
（6）viewer（RO）：监督审计员，拥有全校聚合态势、潮汐预测与统计报表的只读查阅权限。


三、开源组件合规使用说明

1. 后端依赖组件（详见 project/backend/requirements.txt）
- FastAPI 0.115.12（MIT 许可证）
- Starlette 0.46.2（BSD 许可证）
- Uvicorn 0.34.2（BSD 许可证）
- Pydantic 2.11.3（MIT 许可证）
- websockets 15.0.1（BSD 许可证）
- HTTPX 0.28.1（BSD 许可证）
- Pillow 13.0.0（HPND 许可证）

2. 前端依赖组件（详见 project/frontend/package.json）
- Vue 3.5.46（MIT 许可证）
- Vite 6.4.6（MIT 许可证）
- TypeScript 5.6.3（Apache-2.0 许可证）
- Element Plus 2.11.1（MIT 许可证）
- ECharts 6.1.0（Apache-2.0 许可证）
- Pinia 2.3.1（MIT 许可证）
- Vue Router 4.6.5（MIT 许可证）
- lucide-vue-next 0.468.0（ISC 许可证）

3. 数据库与运行时
- SQLite 3：公有领域（Public Domain），由 Python 标准库 sqlite3 提供。
- Python 3.13.0 运行时：PSF（Python Software Foundation）许可证。

上述第三方基础库均采用 MIT、BSD、Apache-2.0、ISC、HPND、PSF 等宽松开源许可证，不包含任何 GPL/AGPL 等传染性受限组件；平台全部核心业务逻辑、数据库模型、潮汐预测算法、多约束调度引擎、智能决策规则推理与前端可视化交互代码均由著作权人独立设计编写。
