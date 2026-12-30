"""Sequential reads bounded by the current file, record or embedded block."""


class Cursor:
    __slots__ = ('data', 'pos', 'limit', 'error', 'endian', 'width')

    def __init__(self, data, error, *, endian='little', width=2):
        self.data, self.pos, self.limit = data, 0, len(data)
        self.error, self.endian, self.width = error, endian, width

    def skip(self, size):
        end = self.pos + size
        if size < 0 or end > self.limit:
            raise ValueError(self.error)
        self.pos = end

    def take(self, size):
        start = self.pos
        self.skip(size)
        return self.data[start:self.pos]

    def number(self, size=None):
        if size is None:
            size = self.width
        start = self.pos
        self.skip(size)
        if size == 1:
            return self.data[start]
        return int.from_bytes(self.data[start:self.pos], self.endian)
