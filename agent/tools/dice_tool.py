import random
from langchain_core.tools import tool

@tool
def harm_dict_tool(quantity: int, value: int, fixed_value: int) -> int:
        """伤害计算工具，用于计算伤害"""
        harm = 0
        for i in range(quantity):
            harm += random.randint(1, value)
        return harm + fixed_value

@tool
def ver_dict_tool(fixed_value: int) -> int:
        """技能检定工具，当玩家需要技能检定时，使用这个工具"""
        if fixed_value == 0:
            return random.randint(1, 100)
        elif fixed_value < 0:
            tens = 0
            for i in range(-fixed_value):
                n = random.randint(0, 9)
                if n > tens:
                    tens = n
            return tens * 10 + random.randint(1, 10)
        elif fixed_value > 0:
            tens = 9
            for i in range(fixed_value):
                n = random.randint(0, 9)
                if n < tens:
                    tens = n
            return tens * 10 + random.randint(1, 10)





