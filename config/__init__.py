"""
Config package initialization.
Configures PyMySQL to act as MySQLdb for Django's MySQL backend.
"""
try:
    import pymysql
    pymysql.install_as_MySQLdb()
    from core.db_pool import install_pool
    install_pool()
except ImportError:
    pass
