# AI 资讯观察室 · Windows x64 免安装版 1.1.0

[下载 AINewsObserver-Windows-x64.zip](https://github.com/luoyifan2020/ai-news-observer/raw/refs/heads/windows-v1.1.0/AINewsObserver-Windows-x64.zip) · [校验值](AINewsObserver-Windows-x64.zip.sha256) · [项目源码与使用指南](https://github.com/luoyifan2020/ai-news-observer/tree/main)

解压整个 ZIP，双击 AINewsObserver.exe。请保留同目录下的 app、runtime 两个文件夹。这个版本自带 Python 运行库，支持 Windows 10/11 x64。启动程序未签名。

首次可双击 Demo-AINews.cmd 查看历史样例。使用自己的订阅时，请保留启动窗口。按 Ctrl+C 退出。升级前关闭程序，备份 data 文件夹，解压到新目录后迁移。

在下载目录打开 PowerShell，查看校验值并与此分支的 .sha256 对照。

```powershell
Get-FileHash .\AINewsObserver-Windows-x64.zip -Algorithm SHA256
```
