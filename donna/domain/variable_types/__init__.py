from types import MappingProxyType

from donna.domain.variable_types.date import DateType
from donna.domain.variable_types.datetime import DateTimeType
from donna.domain.variable_types.decimal import DecimalType
from donna.domain.variable_types.float import FloatType
from donna.domain.variable_types.integer import IntegerType
from donna.domain.variable_types.string import StringType

__all__ = ("BUILTIN_TYPES", "DateType", "DateTimeType", "DecimalType", "FloatType", "IntegerType", "StringType")

BUILTIN_TYPES = MappingProxyType(
    {item.name: item for item in (StringType(), IntegerType(), FloatType(), DecimalType(), DateType(), DateTimeType())}
)
