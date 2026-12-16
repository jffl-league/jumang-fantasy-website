# 协作与权限说明

本文件说明如何把仓库交给协作者（你的朋友）共同开发，并授予尽可能高的权限。

## 1. 授予协作者高权限（GitHub 网页操作）

GitHub 上「尽可能高」的仓库级权限是 **Admin（管理员）**。除仓库所有者（Owner）外，Admin 是最高级别：可管理代码、Issue、PR、设置，以及邀请其他协作者。

步骤：

1. 打开仓库页面 → **Settings** → 左侧 **Collaborators and teams**（协作者与团队）。
2. 在 **Add people** 输入框中搜索你朋友的 GitHub 用户名或邮箱。
3. 在角色下拉框中选择 **Admin**，点击 **Add <用户名> to the repository**。
4. 你的朋友会收到邀请邮件 / 站内通知，**必须接受邀请**后权限才生效。
5. 可接受后，在仓库页面右上角成员列表中确认其角色为 Admin。

角色对照（供参考）：

| 角色 | 能力 |
| --- | --- |
| Admin（管理员） | 最高仓库权限：代码、PR、Issue、仓库设置、邀请协作者、分支保护。仅低于 Owner。 |
| Maintain（维护者） | 管理代码与 PR、Issue，但不能改仓库设置或邀请成员。 |
| Write（写入） | 可推送代码、创建分支与 PR。 |
| Read / Triage | 只读或仅管理 Issue。 |

> 如果朋友需要**完全转移所有权**（改名、删除仓库、管理账单），Owner 无法授予，只能由你在 Settings → Danger Zone 中 **Transfer ownership**。请仅在确定需要时执行，转移后原所有者降为 Admin。

## 2. 推荐的协作方式

- **分支开发**：每位协作者在独立分支上修改，通过 Pull Request 合并，避免直接覆盖主分支。
- **主分支保护**：Settings → Branches → Branch protection rules，对 `main` 启用「要求 PR 审查」「要求状态检查通过」，防止误推。
- **凭据隔离**：任何 ESPN Cookie（`ESPN_SWID` / `ESPN_S2`）只放在各自的运行环境，使用 `.env.example` 作为清单，**绝不提交真实值**。
- **同步前自检**：改动同步链路后，先运行 `python -m src.cli fetch --check-credentials` 与 `python -m src.cli check`，再生成部署包。

## 3. 首次推送到新仓库

在 GitHub 创建仓库时，建议：

- 仓库名例如 `jffl-fantasy-web`；
- **不要**勾选「Initialize this repository with a README / .gitignore / license」，因为本包已包含这些文件；
- 可见性按你的意愿选择 Public 或 Private。

本地推送：

```bash
cd JFFL-Fantasy-Web
git init
git add .
git commit -m "Initial import of JFFL fantasy web and data pipeline"
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main
```

推送前请确认：

1. 目录内**没有** `.env` 文件或任何包含真实 Cookie 的文件（`.gitignore` 已排除，但务必人工复核）。
2. `.env.example` 中只有空的键名，没有真实值。
3. 无需提交历史部署包、备份目录或调试截图（本包已排除）。
