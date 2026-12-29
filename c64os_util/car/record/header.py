"""
Each record within the archive contains a record header. This module provides utilities
for parsing or generating that header.
"""

import io
import typing

from ...util import LC_CODEC
from ..common import CarCompressionType, CarRecordType


class ArchiveRecordHeader:
    """
    An ``ArchiveRecordHeader`` represents a de-serialized record header. It provides
    properties to access the underlying fields.
    """

    MAX_NAME_SIZE = 16
    SIZE = 22

    def __init__(  # pylint: disable=R0913
        self,
        name: str = "",
        size: int = 0,
        record_type: CarRecordType = CarRecordType.SEQFILE,
        compression_type: CarCompressionType = CarCompressionType.NONE,
        lock: int = 0,
    ):
        """
        Create a new record header.

        :param name: The name of this record (not full path).
        :param size: The size of this record.
        :param record_type: The record type (file or directory).
        :param compression_type: The compression type. (Only NONE is supported.)
        :param lock: The lock byte (0 unless the record is locked).
        """
        if not 0 <= lock <= 0xFF:
            raise ValueError(f"the lock byte must be 0 to 255: {lock}")
        self._lock = lock
        self._record_type = record_type
        self._size = size
        self._name = name
        self._compression_type = compression_type

    @property
    def record_type(self) -> CarRecordType:
        """
        Get the record type (file or directory).

        :return: The record type.
        """
        return self._record_type

    @property
    def size(self) -> int:
        """
        Get the record size.

        :return: The record size.
        """
        return self._size

    @property
    def name(self) -> str:
        """
        Get the record name.

        :return: The record name.
        """
        return self._name

    @property
    def compression_type(self) -> CarCompressionType:
        """
        Get the record compression type. (Only NONE is supported.)

        :return: The record compression type.
        """
        return self._compression_type

    @property
    def lock(self) -> int:
        """
        Get the lock byte.

        :return: The lock byte (0 unless the record is locked).
        """
        return self._lock

    def serialize(self, buffer: typing.BinaryIO):
        """
        Convert this header into binary data and write it to a buffer.

        :param buffer: The buffer into which to write.
        """
        self.record_type.serialize(buffer)
        buffer.write(bytes([self.lock]))
        buffer.write(self.size.to_bytes(3, "little"))
        name_bytes = self.name.encode(LC_CODEC)
        name_bytes = name_bytes.ljust(ArchiveRecordHeader.MAX_NAME_SIZE, b"\xA0")
        buffer.write(name_bytes)
        self.compression_type.serialize(buffer)

    @staticmethod
    def deserialize(buffer: typing.BinaryIO) -> "ArchiveRecordHeader":
        """
        Read binary data from a buffer and parse it into a record header.

        :param buffer: The buffer from which to read.
        :return: The parsed record header object.
        """
        data = buffer.read(ArchiveRecordHeader.SIZE)
        if len(data) < ArchiveRecordHeader.SIZE:
            raise ValueError("truncated CAR archive: a record header is incomplete")
        name = data[5:21].rstrip(b"\xA0").decode(LC_CODEC)
        try:
            record_type = CarRecordType.deserialize(io.BytesIO(data[:1]))
            compression_type = CarCompressionType.deserialize(io.BytesIO(data[21:]))
        except ValueError as error:
            raise ValueError(f"cannot read the record {name!r}: {error}") from None
        return ArchiveRecordHeader(
            name=name,
            size=int.from_bytes(data[2:5], "little"),
            record_type=record_type,
            compression_type=compression_type,
            lock=data[1],
        )
