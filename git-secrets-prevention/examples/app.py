"""Example configuration loaded from the process environment."""
import os

api_key = os.getenv("APP_API_KEY")
database_password = os.getenv("DATABASE_PASSWORD")