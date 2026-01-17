"""
Adapters module - External system integrations
"""

from .base import BaseAdapter
from .ats import ATSAdapter
from .email import EmailAdapter
from .calendar import CalendarAdapter

__all__ = ["BaseAdapter", "ATSAdapter", "EmailAdapter", "CalendarAdapter"]
