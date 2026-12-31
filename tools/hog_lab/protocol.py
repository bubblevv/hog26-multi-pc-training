"""Small shared checks for the launcher and match library, independent of game engines."""
import re


IDENTIFIER = re.compile(r'[a-z0-9][a-z0-9_-]{0,79}')


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError('对局或路线编号无效')
    return value


def duel_version(native_mumu, render_mumu):
    if render_mumu is not None:
        return f'hog26-duels-7-{native_mumu}-render-{render_mumu}'.encode()
    return f'hog26-duels-2-{native_mumu}'.encode()
