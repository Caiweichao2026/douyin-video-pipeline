# 参与贡献

谢谢你想帮这个项目变得更好！下面是提交修改的简单流程。

## 一、提 Issue（提问题 / 提需求）

- 说明你要做什么、遇到了什么情况
- 用到的素材/系统：Python 版本、FFmpeg 版本、操作系统
- **不要**在 Issue 里贴 API key、密码、客户数据或公司内部素材

## 二、提 Pull Request（带着修改来）

1. 先在本仓库右上角点 **Fork**，复制一份到你自己的账号
2. 把你 Fork 的仓库 clone 到本地：

   ```bat
   git clone https://github.com/<你的用户名>/douyin-video-pipeline.git
   cd douyin-video-pipeline
   git switch -c feat/你的功能名
   ```

3. 在分支上改代码 / 写文档，然后提交：

   ```bat
   git add .
   git commit -m "feat: 说明这次改了什么"
   git push -u origin feat/你的功能名
   ```

4. 回到 GitHub，点 **Compare & pull request**，填清楚：
   - 改了什么、为什么改
   - 怎么验证的（跑了哪个命令、看到什么结果）
5. 等维护者 Review（可以提意见、要求再改），通过后就会 Merge 进 `main`

## 三、提交内容约定

- **不要提交**：`.env`、密钥、token、账号、客户数据、公司素材
- 素材（视频/图片/BGM）不随仓库分发，请自备；仓库里只放代码和示例配置
- 提交前先本地跑一下：

  ```bat
  python -m pip install -r requirements.txt
  python scripts\build_videos.py --spec spec.example.json
  ```

- 一次 PR 尽量只做一件事；文案/文档改动可以直接提
- 提交信息建议用简短中文，例如：
  - `fix: 修复字幕时间错位`
  - `docs: 补充 Windows 安装说明`
  - `feat: 新增字幕样式配置`

## 四、许可

提交贡献即表示你同意以本项目的 [MIT 许可证](LICENSE) 发布你的修改。
