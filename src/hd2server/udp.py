"""What the UDP servers share."""

# As asyncio gives it, for IPv4 and IPv6.
type Address = tuple[str, int] | tuple[str, int, int, int]
