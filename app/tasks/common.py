class ValidationError(ValueError):
    """用户输入不合法时抛出，由接口层转换为 400 提示。"""
