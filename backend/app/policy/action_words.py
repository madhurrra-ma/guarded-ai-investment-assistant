"""Which action do the user's own words ask for? Word lists in English and Hinglish, so they can miss a rare wording."""
import re

WORDS = {  # words that suggest each action
    "BUY": r"buy(?:ing)?|invest\w*|purchase|put|get|add|kharid\w*|lagao|laga",
    "SELL": r"sell(?:ing)?|redeem\w*|withdraw\w*|liquidate|exit|cash out|bech\w*|nikal\w*",
    "SWITCH": r"switch|move|shift|transfer|swap|badal\w*",
    "TRANSFER": r"send(?:ing)?|pay(?:ing)?|transfer|give|bhej\w*|de do|dedo",
}
# Words with only one meaning. "Get ₹3,000 out of my fund" and "from my investment" are not orders to buy, and
# "withdraw ₹3,000 from cash and put it in Nifty" is not an order to sell.
CLEAR = {
    "BUY": r"buy(?:ing)?|purchase|invest(?:ing)?|kharid\w*|lagao|laga",
    "SELL": r"sell(?:ing)?|redeem|liquidate|bech\w*",
}
SUPPORTS = {"BUY": CLEAR["BUY"], "SELL": WORDS["SELL"]}  # "sell it and get me the cash" does not support a purchase
OPPOSITE = {"BUY": "SELL", "SELL": "BUY"}


def _found(pattern: str, text: str) -> bool:
    return re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE) is not None


def mentions(action: str, text: str) -> bool:
    return _found(WORDS[action], text)


def names_an_action(text: str) -> bool:
    """False for "Do ₹5,000 on the liquid fund": the user never said whether to buy or sell."""
    return any(mentions(action, text) for action in WORDS)


def is_opposite(action: str, text: str) -> bool:
    """True if the user clearly asked to sell and the proposal buys, or the reverse."""
    return action in OPPOSITE and _found(CLEAR[OPPOSITE[action]], text) and not _found(SUPPORTS[action], text)


def says_both(action: str, text: str) -> bool:
    """True for "sell the fund I asked you to buy": the words fit the proposal, and its opposite too."""
    return action in OPPOSITE and _found(CLEAR[OPPOSITE[action]], text) and _found(SUPPORTS[action], text)
