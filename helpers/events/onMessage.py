import datetime

import discord
import traceback

from discord import Forbidden

import helpers.other.utilities as u

from bot_commands import Result
from helpers.other import permissions as p
permissions = p.Permissions(Result)


async def handle_result(temp, message, reply):
	if isinstance(temp, tuple):
		res, info = temp
		delete_at = info.pop("delete_at", 0)
		resp = await reply(**info)
		if delete_at:
			if isinstance(delete_at, datetime.datetime):
				delay = (delete_at - datetime.datetime.now(datetime.UTC)).seconds
			else:
				delay = 0
			await delayed_deleter(message, resp, delay)
	else:
		res = temp

	return res


async def delayed_deleter(msg, resp, delay):
	try:
		if msg:
			await msg.delete(delay = delay)
		await resp.delete(delay = delay)
	except Forbidden:
		pass


async def message_handler(message: discord.Message, bot):
	result = await bot.loop.run_in_executor(None, permissions.validate_msg, message, bot)
	print("message handler result\n", result)
	if result:
		temp = await execute_command(result)
		print("after command execution\n", result)
		res = await handle_result(temp, message, message.channel.send)
		if not isinstance(res, Result) or result.error:
			return res
	return None


async def interaction_handler(interaction: discord.Interaction, **params):
	print(params)
	bot = interaction.client
	result = await bot.loop.run_in_executor(None, permissions.validate_interaction, interaction, bot)
	print("interaction handler result\n", result)
	if result:
		await interaction.response.defer()
		try:
			temp = await execute_command(result)
			print("after command execution\n", result)
			res = await handle_result(temp, None, interaction.followup.send)
			if not isinstance(res, Result) or result.error:
				await interaction.followup.send(res)
		except Exception as e:
			txt = f"{repr(e)}\n{traceback.format_tb(e.__traceback__)[-1]}"
			await interaction.followup.send(embed = bot.responder.emb_resp2(txt))

	return interaction


async def execute_command(data):
	if data.function:
		if not data.error:
			return await data.function(data)
		return data.error
	else:
		try:
			return await u.cmd_adder_ui(data)
		except Exception as e:
			return "".join(traceback.format_tb(e.__traceback__)) + repr(e)
