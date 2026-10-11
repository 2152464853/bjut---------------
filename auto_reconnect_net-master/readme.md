# 说明

> 本脚本仅适用于北京工业大学内部断网重连。

`马春杰  2022年01月11日`

咱们学校的`ipv6`经常性的会自动断开，这时六维之类的就会无法打开。所以有了这个脚本，之前写的是自动判断`ipv6`是否连接，现在修改了一下，改成了自动判断当前是否联网，如果没有联网，就自动登录网关联网。

## 使用说明

使用非常简单，首先克隆一下仓库：

```bash
git clone git@gitee.com:bjut_about/auto_reconnect_net.git
```

然后修改`bjutNet/login.py`下的账号密码信息。

之后先手动测试下是否成功：

```bash
python3 net_test.py
```

如果当前网络没问题的话，会显示：

```
2022-01-11 21:33:31 打开成功
[Finished in 833ms]
```

如果当前没有网络，会依次判断`url`中的网站，判断时间可能会有点长，稍等一下。之后会自动登录网关。

下面可以设置脚本自动运行，建议`5分钟`运行一次。

可以使用`crontab`进行定时运行，比如：

```bash
*/5 * * * * /Users/mcj/anaconda3/bin/python3 /Users/mcj/auto_reconnect_net/net_test.py
```

就是每隔`5分钟`运行一次。

## todo

- [ ] Windows端设置自动运行的说明
- [ ] 脚本自动运行
- [ ] 自动邮件通知

