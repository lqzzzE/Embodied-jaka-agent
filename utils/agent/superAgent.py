import os
import sys
import time
import platform
import subprocess
import json

from volcenginesdkarkruntime import Ark
from volcenginesdkarkruntime.types.chat import ChatCompletion
from dotenv import load_dotenv


sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'move'))
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'arm'))
# sys.path.append(os.path.join(os.path.dirname(__file__), '../..', '/config/lib'))
import moveController
# import armControl
import armTest

class SuperAgent:
    def __init__(self, tool_path = os.path.join(os.path.dirname(__file__), '../..', 'config/jsonDir/tools.json')):
        # 类初始化
        self.moveController = moveController.MoveController()
        # 加载 .env 文件中的环境变量，注意修改根目录的环境变量
        load_dotenv()
        self.client = Ark()

        # 工具初始化
        self.tool_path = tool_path
        
        # TCP
        # self.armControl = armControl.RobotServer()
        self.armControl = armTest.RobotServer()
        while not self.moveController.connect():
            print("\033[93mCould not connect to the robot. Retrying in 2 seconds...\033[0m")
            time.sleep(2)  # 等待3秒后再次尝试连接

        while not self.can_ping("8.8.8.8"):
            print("\033[93mCould not connect to the Internet. Retrying in 2 seconds...\033[0m")
            time.sleep(2)  # 等待3秒后再次尝试连接

        self.system_prompt = """你是一个协作机器人，你有以下的功能：
                    1. 取消移动
                    2. 移动到预先设置的点位
                    3. 抓取物体并且放置
                    """


        self.messages = [{"role": "system", "content": self.system_prompt}]
        self.tools = self._load_tools()
        

        # 变量初始化
        self.move_connected = False
        if self.moveController.connect():
            self.move_connected = True
            print("机器人底盘初始化成功")

    def can_ping(self, ip: str, timeout_s: float = 2.0) -> bool:
        """
        跨平台 ping 检查（Windows/macOS/Linux），
        通过 subprocess 的 timeout 控制等待时长，不依赖 ping 的 -W/-w 细节。
        """
        is_windows = platform.system().lower() == "windows"
        count_flag = "-n" if is_windows else "-c"
        cmd = ["ping", count_flag, "1", ip]

        try:
            # 超过 timeout_s 没有返回就认定为失败
            result = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=timeout_s
            )
            return result.returncode == 0
        except subprocess.TimeoutExpired:
            return False
        except Exception:
            return False

    
    def _load_tools(self):
        """从 JSON 文件加载工具定义"""
        with open(self.tool_path, "r", 
                  encoding="utf-8") as f:
            return json.load(f)
        
    def is_cancel_intent(self, text: str) -> bool:
        """
        简单的关键词检测：如果用户话语中包含“取消/停止/中止/abort/stop”等词，
        就认为是取消移动意图。你可以根据需要拓展或改成意图分类器。
        """
        if not text:
            return False
        t = text.lower()
        cancel_keywords = [
            "取消", "停止", "中止", "abort", "stop", "cancel", "不要移动",
            "不要", "终止", "停止移动"
        ]
        for kw in cancel_keywords:
            if kw in t:
                return True
        return False

    def add_user_message(self, content: str):
        # self.messages = [{"role": "system", "content": self.system_prompt}]
        self.order = content
        self.messages = [{"role": "system", "content": self.system_prompt},
                 {"role": "user", "content": str(content)}]
        
        # 预先构建请求模板，但不执行
        self.request_params = {
            "model": "ep-20260703124509-6c7lz", # "doubao-seed-1-6-flash-250715", "deepseek-r1-250528", "deepseek-v3-1-250821"
            "messages": self.messages,
            "tools": self.tools,
            # "thinking": {"type": "auto"} #  auto disabled enabled
        }

        # print(f"self.messages: {self.messages}")
    def _execute_tool_calls(self):
        # 1. 第一次请求：模型决定调用什么工具
        completion: ChatCompletion = self.client.chat.completions.create(**self.request_params)
        response = completion.choices[0].message
        
        # 将模型发出的 tool_calls 请求存入历史
        self.messages.append(response.model_dump())

        if completion.choices[0].finish_reason == "tool_calls":
            for tool_call in response.tool_calls:
                tool_name = tool_call.function.name
                arguments = json.loads(tool_call.function.arguments)
                
                print(f"🔧 执行工具: {tool_name}")
                tool_result = "工具执行失败" # 默认结果

                # 执行逻辑
                if tool_name == "move_to_location":
                    location_name = arguments.get("location_name", "")
                    # 这里执行移动，并捕获成功与否
                    success = self.moveController.move_to_marker(location_name)
                    tool_result = f"移动到 {location_name} 已完成" if success else f"移动到 {location_name} 失败"

                elif tool_name == "cancel_move":
                    tool_result = self.moveController.cancel_move()

                elif tool_name == "pickAndPlace":
                    color = arguments.get("color", "")
                    number = arguments.get("number", "")
                    tool_result = self.armControl.pickAndPlace(color, number)
                    if tool_result == "抓取失败":
                        print("抓取失败")
                        # break
                    print("抓取成功")

                elif tool_name == "order_coffee":
                    drink_type = arguments.get("drink_type", "")
                    toppings = arguments.get("toppings", [])

                    # 菜单定义
                    standard_menu = ["拿铁", "美式"]
                    valid_toppings = ["开心果", "椰果", "奥利奥"]
                    
                    is_valid_order = False

                    # 逻辑判断
                    if drink_type in standard_menu:
                        is_valid_order = True
                    elif drink_type == "随心搭配":
                        # 必须有配料，且所有提取到的配料都在支持列表中
                        if toppings and all(item in valid_toppings for item in toppings):
                            is_valid_order = True

                    # 执行动作
                    if is_valid_order:
                        # TODO: 替换为实际的 TTS 语音调用代码
                        print("稍后就为您制作")
                        
                        # TODO: 替换为实际的局域网通信代码（如 requests.post, TCP socket, 或 ROS publisher）
                        print(f"发送指令至咖啡机器人 -> 饮品: {drink_type}, 配料: {toppings}")
                        
                        tool_result = "点餐成功，已发送指令"
                    else:
                        # TODO: 替换为实际的 TTS 语音调用代码
                        print("抱歉，我们暂时没有这些")
                        tool_result = "点餐失败，顾客点了菜单外物品"

                else:
                    print(f"❌ 未知的工具函数: {tool_name}")
                self.messages.append({
                    "role": "tool",
                    "content": str(tool_result),
                    "tool_call_id": tool_call.id
                })
                final_completion = self.client.chat.completions.create(
                model=self.request_params["model"],
                messages=self.messages, # 此时 messages 列表里全是 dict，不会报错了
                tools=self.tools
            )
            print("模型最终反馈:", final_completion.choices[0].message.content)
            # 可选：将最终回复也存入历史，保持完整对话流
            self.messages.append(final_completion.choices[0].message.model_dump())

        elif completion.choices[0].finish_reason == "stop":
            print("模型回复:", response.content)
                # break

    def run(self, userMsg):
        self.add_user_message(userMsg)
        self._execute_tool_calls()
               
import sys, os
# sys.path.append(os.path.join(os.path.dirname(__file__), 'utils/move')) # 选择把move文件夹的文件夹的路径传进去
     
'''if __name__ == '__main__':
    superAgent = SuperAgent()
    superAgent.run("请前往工作间")
    moveControl = moveController.MoveController()
    if not moveControl.connect():
        print("Could not connect to the robot. Exiting.")'''

    # 可以先登录网页端确保网页端的标记点已经创建好，或者切换到自己的建图(建图确保准确否则可能移动失败)
    # moveControl.move_to_marker("客厅") 
