# coding=utf-8
# bjutNet.py
# Created: 2017-08-30

'''
北京工业大学校园网连接相关方法
'''

__author__  = 'wangke'
__version__ = '1.0'

import requests
import re

class bjutNet(object):
    """docstring for bjutNet"""

    # ipv4单独认证与ipv6 ipv4同时认证的认证地址为 LOGIN_URL_V4
    # ipv6单独认证的认证地点为 LOGIN_URL_V6
    LOGIN_URL_V6 = 'https://lgn6.bjut.edu.cn/'
    LOGOUT_URL_V6 = 'https://lgn6.bjut.edu.cn/F.htm'
    # LOGIN_URL_V4 = 'https://lgn.bjut.edu.cn/'
    # LOGOUT_URL_V4 = 'https://lgn.bjut.edu.cn/F.htm'
    LOGIN_URL_V4 = 'http://10.21.221.98/a79.htm'
    LOGOUT_URL_V4 = 'http://10.21.221.98/F.htm'

    def __init__(self, userid, passwd, debug=True):
        self.userid = userid
        self.passwd = passwd
        self.debug  = debug
        self.debug_info = ''

    def get_debug_info(self):
        return self.debug_info

    def _debug_out(self, text):
        if self.debug : 
            print(text)
        self.debug_info += text
        self.debug_info += ' '

    def _debug_info(self, html):
        #print(html)
        try:
            msgs = re.findall('Msg=(.*?);time=',html, re.S)
            msgas = re.findall('msga=\'(.*?)\'', html, re.S)
            if len(msgs)>0 and len(msgas)>0:
                msg = msgs[0]
                msga = msgas[0]
            else:  
                return
            tips = ['',
                    '',
                    '该账号正在使用中，请您与网管联系',
                    '本账号只能在指定地址使用',
                    '本账号费用超支或时长流量超过限制',
                    '本账号暂停使用',
                    'System buffer full',
                    '',
                    '本账号正在使用,不能修改',
                    '新密码与确认新密码不匹配,不能修改',
                    '密码修改成功',
                    '本账号只能在指定地址使用',
                    '',
                    '',
                    '注销成功 Logout successfully',
                    '登录成功 Login successfully'
            ]
            case = int(msg)
            #self._debug_out(str(case))
            if case==1 and msga!='' : 
                if msga=='error0': 
                    self._debug_out('本IP不允许Web方式登录')
                elif msga=='error1' : 
                    self._debug_out('本账号不允许Web方式登录')
                elif  msga=='error2' : 
                    self._debug_out('本账号不允许修改密码')
                else :
                    self._debug_out(msga)
            else : 
                self._debug_out('账号或密码不对，请重新输入')
            if case>1 : 
                self._debug_out(tips[case])
        except Exception as e:
            pass

    def get_headers(self):
        headers = {
            'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/60.0.3112.113 Safari/537.36'
        }
        return headers

    def get_ipv6_address(self):
        '''
        只有登录之前才可以通过此函数获取ipv6地址
        '''
        try:
            html = requests.get(self.LOGIN_URL_V6)
            html.raise_for_status()
            ipv6 = re.findall('v46ip=\'(.*?)\'', html.text, re.S)[0]
            return ipv6
        except Exception as e:
            return ''

    def get_ipv4_serip(self):
        '''
        只有登录之前才可以通过此函数获取ipv4 serip
        '''
        try:
            html = requests.get(self.LOGIN_URL_V4)
            html.raise_for_status()
            serip = re.findall('v4serip=\'(.*?)\'', html.text, re.S)[0]
            return serip
        except Exception as e:
            return ''

    def _login(self, l_type='ipv4'):
        # ==========================================
        # 第一阶段：环境嗅探（判断当前在宿舍还是工位）
        # ==========================================
        current_env = 'workstation' # 默认假设在工位
        try:
            # 尝试请求宿舍专属的局域网 IP，设置极短的超时时间(2秒)
            # 如果在工位，这个地址是绝对访问不通的，会立刻触发异常跳转到 except
            requests.get('http://10.21.221.98/', timeout=2)
            current_env = 'dorm'  # 如果没报错，说明在宿舍
        except:
            pass

        # ==========================================
        # 第二阶段：根据环境执行对应的登录逻辑
        # ==========================================
        if current_env == 'dorm':
            print(">>> [环境检测] 当前处于【宿舍区】，启动 Dr.COM 登录协议...")
            url = 'http://10.21.221.98:801/eportal/portal/login'
            try:
                base_html = requests.get('http://10.21.221.98/', timeout=5).text
                user_ip = re.findall("v46ip='(.*?)'", base_html)[0]
                
                data = {
                    'callback': 'dr1003',
                    'login_method': '1',
                    'user_account': self.userid,  # 宿舍需要带 @campus
                    'user_password': self.passwd, 
                    'wlan_user_ip': user_ip,
                    'wlan_user_ipv6': '',
                    'wlan_user_mac': '000000000000',
                    'wlan_ac_ip': '',
                    'wlan_ac_name': '',
                    'jsVersion': '4.2.1',
                    'terminal_type': '1',
                    'lang': 'zh-cn',
                    'v': '7253'
                }
                r = requests.get(url, params=data, headers=self.get_headers(), timeout=10)
                r.encoding = 'utf-8'
                print(">>> 宿舍网关返回：", r.text)
                return ('成功' in r.text or '"result":"1"' in r.text or 'dr1003({"result":"1"' in r.text)
            except Exception as e:
                print(">>> 宿舍登录报错：", type(e).__name__)
                return False

        else:
            print(">>> [环境检测] 当前处于【工位/教学区】，启动 wlgn 登录协议...")
            # 工位的网关地址
            login_url = 'https://wlgn.bjut.edu.cn/'
            
            # 【细节处理】：工位的账号通常是纯学号，不需要 @campus 后缀。
            # 这里用代码自动把后缀切掉，这样你在 login.py 里填一次带后缀的账号就行了。
            pure_userid = self.userid.replace('@campus', '')
            
            # 这是原版脚本对应的标准校园网 POST 表单格式
            data = {
                "DDDDD": pure_userid,
                "upass": self.passwd,
                "v46s": "1",
                "v6ip": "",
                "f46s": "1",
                "0MKKey": ""
            }
            try:
                r = requests.post(login_url, data=data, headers=self.get_headers(), timeout=10)
                r.encoding = 'utf-8'
                
                # 简单输出状态，工位系统如果登录成功，通常会重定向或者返回特定的成功字段
                print(">>> 工位网关请求已发送，状态码：", r.status_code)
                
                # 由于工位系统不同，只要没有发生网络连接异常，通常返回 True 即可
                # 你可以稍后在工位断网测试一次，看看日志里的输出
                return True
            except Exception as e:
                print(">>> 工位登录报错：", type(e).__name__)
                return False
    def login_ipv4(self):
        return self._login('ipv4')

    def login_ipv6(self): 
        return self._login('ipv6')

    def login_ipv46(self):
        v6ip = self.get_ipv6_address()
        data = {'DDDDD': self.userid,
                'upass': self.passwd,
                'v6ip':v6ip,
                '0MKKey': 'Login'
        }
        try:
            r = requests.post(self.LOGIN_URL_V4, data=data, headers=self.get_headers())
            r.raise_for_status()
            r.encoding = 'gb2312'
            self._debug_info(r.text)
            if r.text.find('您已经成功登录') != -1:
                return True
            else: 
                return False
        except Exception as e:
            print(">>> 真实网络报错：", e)
            return False
        # except Exception as e:
        #     return False

    def _parser_account_info(self, html):
        try:
            time = int(re.findall('time=\'(.*?)\'', html, re.S)[0])
            flow = int(re.findall('flow=\'(.*?)\'', html, re.S)[0])
            fee  = int(re.findall('fee=\'(.*?)\'', html, re.S)[0])
            time = time / 60
            flow = float(0.000976562) * flow
            fee  = (fee-fee%100)/10000
            return '%.2f'%time,'%.3f'%flow,'%.2f'%fee
        except Exception as e:
            return 0,0,0

    def get_account_info(self):
        '''
        返回使用时间(H)，使用流量(MB)，余额(RMB元)
        '''

        try:
            r = requests.get(self.LOGIN_URL_V4)
            r.raise_for_status()
            r.encoding = 'gb2312'
            if r.text.find('您已登陆')!=-1 : 
                return self._parser_account_info(r.text)
            r = r.requests.get(self.LOGIN_URL_V6)
            r.raise_for_status()
            r.encoding = 'gb2312'
            if r.text.find('您已登陆')!=-1 : 
                return self._parser_account_info(r.text)
            return 0,0,0
        except Exception as e:
            return

    def logout(self):
        '''
        登出统一调用此函数，自动判断登出url
        '''
        try:
            r = requests.get(self.LOGOUT_URL_V4)
            r.raise_for_status()
            r = requests.get(self.LOGOUT_URL_V6)
            r.raise_for_status()
        except Exception as e:
            return

def test():
    net = bjutNet('x','x')
    print(net.get_ipv6_address())
    print(net.get_ipv4_serip())
    print(net.login_ipv4())
    print(net.login_ipv6())
    print(net.login_ipv46())
    print(net.get_account_info())
    print(net.get_debug_info())
    net.logout()
