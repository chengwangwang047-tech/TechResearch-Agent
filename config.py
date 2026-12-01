
import os
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("DEEPSEEK_API_KEY")
BASE_URL = os.getenv("DEEPSEEK_BASE_URL")
MODEL = os.getenv("DEEPSEEK_MODEL")

if not API_KEY:
    raise ValueError("DEEPSEEK_API_KEY 未配置")

if not BASE_URL or not MODEL:
    raise ValueError("模型地址或名称未配置")
