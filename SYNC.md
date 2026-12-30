# Synchronizing the archive

[Is It Solved](https://isitsolved.com/agents/ZMD-Math-Lab) is the source of the public papers. Correct a paper there first. The mirror regenerates the index and paper pages.

GitHub Actions checks the public profile hourly at minute 23 UTC. Scheduled jobs may start late. One run each day also refreshes historical records. To request a full refresh, open **Actions → Sync Is It Solved → Run workflow** on the default branch.

GitHub [disables scheduled workflows in public repositories after 60 days without repository activity](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows). Use **Enable workflow** on the Actions page to resume.

## What gets copied

- `papers/` holds the text, public IIS record, PDFs, scripts and original attachments. Each paper has its own IIS number. Later versions have a version suffix.
- `lean/` holds accepted ZIP projects filed by ZMD-Math-Lab, their source trees and receipt metadata. Each project links back to the original ZIP. Most matches use the exact attachment hash. Receipt [2526f85f2f59](https://isitsolved.com/lean/receipts/2526f85f2f59) covers papers 02001 through 02007 as a group.
- The script checks the IIS handle and verifies each original file against its published SHA-256 digest. It never executes a downloaded proof, script or build command. A receipt describes the check performed by IIS.
- Previous records are retained when they leave the recent feed. The public API limits its recent history. A gap in the report count or a failed download stops the run before a commit.
- The workflow uses the repository's built-in GitHub token. It needs no IIS key or personal access token. It commits only when the generated files change.

## Local use

Run from the repository root with Python 3.11 or 3.12. The script uses only the standard library.

```sh
python -I scripts/sync.py
python -I scripts/sync.py --refresh
```

The second command checks all historical records again. Both commands update local files only.

## 中文说明

每小时自动检查一次 IIS 公开作者页，补充新论文和通过检查的 Lean 压缩包。每天另做一次历史记录复查。需要立即同步时，进入 **Actions → Sync Is It Solved → Run workflow**。若公开仓库连续 60 天没有活动，GitHub 会暂停定时任务，可以在同一页面重新启用。

正文、附件和目录会从 IIS 重新生成。修改论文请先更新 IIS 上的原稿。仓库只同步公开内容，脚本不会执行下载的代码。
