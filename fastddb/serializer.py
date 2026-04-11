"""
Serializer and deserializer for DynamoDB data types.

This module provides utilities for converting between Python objects
and DynamoDB's type system. It extends boto3's TypeSerializer and
TypeDeserializer with fixes for handling Binary data from JSON streams.

Usage:
    >>> from serializer import serialize, deserialize
    >>> item = {'id': '123', 'data': b'bytes'}
    >>> serialized = serialize(item)
    >>> deserialized = deserialize(serialized)

Key Features:
    - Serialize Python dicts to DynamoDB format
    - Deserialize DynamoDB responses to Python objects
    - Handle Binary type from base64 encoded JSON streams
"""

import base64

from boto3.dynamodb.types import Binary
from boto3.dynamodb.types import TypeDeserializer as TypeDeserializer_
from boto3.dynamodb.types import TypeSerializer


class TypeDeserializer(TypeDeserializer_):
    """
    This class override fixes the ValueError issue when deserializing the Binary type
    from a JSON stream. The default TypeDeserializer does not handle the base64
    string transformation correctly.
    """

    @classmethod
    def deserialize(cls, value):
        """The method to deserialize the DynamoDB data types.

        :param value: A DynamoDB value to be deserialized to a pythonic value.
            Here are the various conversions:

            DynamoDB                                Python
            --------                                ------
            {'NULL': True}                          None
            {'BOOL': True/False}                    True/False
            {'N': str(value)}                       Decimal(str(value))
            {'S': string}                           string
            {'B': bytes}                            Binary(bytes)
            {'NS': [str(value)]}                    set([Decimal(str(value))])
            {'SS': [string]}                        set([string])
            {'BS': [bytes]}                         set([bytes])
            {'L': list}                             list
            {'M': dict}                             dict

        :returns: The pythonic value of the DynamoDB type.
        """
        deserializer = cls()
        return TypeDeserializer.deserialize(deserializer, value)

    def _deserialize_b(self, value):
        # Need to override this method to fix ValueError issue.
        # A JSON stream contains the Binary type in form of a base64 string, which is
        # by default not deserializable by the TypeDeserializer.
        if isinstance(value, str):
            # Decode the base64 string to bytes
            value = base64.b64decode(value)
        return Binary(value)


def serialize(item_dict: dict):
    """
    Serializes a dictionary into a format compatible with DynamoDB.

    This function takes a dictionary and uses the TypeSerializer from
    boto3.dynamodb.types to convert each value into a format that can be
    stored in DynamoDB.

    Args:
        item_dict (dict): The dictionary to be serialized.

    Returns:
        dict: A new dictionary with the same keys as the input dictionary,
              but with values serialized for DynamoDB storage.
    """

    serializer = TypeSerializer()
    return {k: serializer.serialize(v) for k, v in item_dict.items()}


def deserialize(value):
    """Deserializes a DynamoDB value to a Pythonic value.

    This function takes a DynamoDB formatted value (as a dictionary with
    type indicators like 'S', 'N', 'B', etc.) and converts it to its
    corresponding Python type.

    Args:
        value (_AttributeValueTypeDef): A DynamoDB value to be deserialized.
            Here are the various conversions:

            DynamoDB                                Python
            --------                                ------
            {'NULL': True}                          None
            {'BOOL': True/False}                    True/False
            {'N': str(value)}                       Decimal(str(value))
            {'S': string}                           string
            {'B': bytes}                            Binary(bytes)
            {'NS': [str(value)]}                    set([Decimal(str(value))])
            {'SS': [string]}                        set([string])
            {'BS': [bytes]}                         set([bytes])
            {'L': list}                             list
            {'M': dict}                             dict

    Returns:
        The pythonic value of the DynamoDB type.
    """

    deserializer = TypeDeserializer()
    return deserializer.deserialize(value)
