from helpers.other.permissions import Permissions
from . import Result


@Permissions.register_command("owner")
async def sync(data: Result):
	"""sync commands"""
	if guild_id := data.args.get("0"):
		guild = data.bot.get_guild(int(guild_id))
	else:
		guild = None
	await data.bot.grow_app_commands(guild)
	await data.message.channel.send("TEST")
	await data.bot.sync_app_commands(guild)
	await data.message.channel.send("TEST")
	return data
