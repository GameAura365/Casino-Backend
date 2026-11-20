"""
Core package initialization.
Configures PyMySQL to act as MySQLdb for Django's MySQL database backend.
"""
import pymysql

pymysql.install_as_MySQLdb()

