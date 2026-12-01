import json
import re
import sqlite3
import sys
import threading
import typing

import pymongo.database
from pymongo import MongoClient, errors
from typing import Union, Any, Self

if __name__ == '__main__':
	from helpers.other import make_sql as sql
	DB_INSTANCE = "MyBot"
	DATABASE = "data/MyBot_test.db"
	
	try:
		import os
		
		os.remove(DATABASE)
		os.remove(DATABASE + "-journal")
	except FileNotFoundError:
		pass

else:
	DB_INSTANCE = "MyBot"
	DATABASE = "data/MyBot.db"
	from . import make_sql as sql
	

class Key(str):

	__instances = {}
	key_pattern = re.compile(r"(EL_(?P<num>\d+))|(\[(?P<lis>.*)_LIST])|(\[(?P<dic>.*)_DICT])")

	def __new__(cls, data = ''):
		instance = cls.__instances.get(data, cls.__instances.get(f"[{data}]", None))
		if instance is None:
			cls.__instances[data] = instance = super().__new__(cls, data)
		return instance

	def real(self):
		m = self.key_pattern.match(self)
		if not m:
			return self, self, self.strip("[]")

		k, v = next(filter(lambda kv: kv[1] is not None, m.groupdict().items()), [None, None])
		match k:
			case "num":
				return self, "EL", int(v)
			case "lis":
				return self, "LIST", v
			case "dic":
				return self, f"{v}_nestedTable", v
			case _:
				raise RuntimeError(f"Unmatchable key '{self}'!")


class SQLDataObj(dict):
	
	def __init__(self, data):
		temp = {}
		for k, v in data.items():
			if isinstance(v, dict) and not isinstance(v, SQLDataObj):
				v = SQLDataObj(v)
			temp[Key(k)] = v
		super().__init__(temp)
		self.fixed = False
		self.internal = {}
		self.key_mapping = {}
		
	def __setitem__(self, key: str | tuple[int | str, typing.Any], value):
		if isinstance(key, tuple):
			idx, el = key
			val = el.__class__.mro()[-2].__name__.upper()  # let's hope "el" never is "object"... don't want to add another if check here

			if isinstance(idx, int):
				fixed_key = "EL"
				k = Key(f"{fixed_key}_{val}")
				d = SQLDataObj({k: value, Key("REFS_"): 0})
				d.fixed = True
				temp = self.internal.get(fixed_key, [])
				k = Key(f"{fixed_key}_{idx}")
				temp.append((k, d))
				self.internal[fixed_key] = temp
			elif isinstance(idx, str):
				# v = SQLDataObj({f"EL": d})
				# v.fixed = True
				fixed_key = f"[{idx}_{val}]"
			else:
				raise RuntimeError(f"Unhandled type {type(idx)}")
			self.key_mapping[idx] = fixed_key
		else:
			fixed_key = key
		self.update({Key(fixed_key): value})
		
	def items(self):
		ret = {}
		for key in self:
			if self.internal and key in self.internal:
				ret.update(self.internal[key])
		if ret:
			temp = self.get("REFS_", None)
			if temp is not None:
				ret.update({Key("REFS_"): temp})
			return ret.items()

		return super().items()
	
	def keys(self):
		ret = self.items()
		return next(zip(*ret))
	
	def values(self):
		ret = self.items()
		temp = zip(*ret)
		next(temp)
		return next(temp)
	
	def copy(self):
		ret = SQLDataObj(self)
		ret.fixed = self.fixed
		ret.internal = self.internal
		ret.key_mapping = self.key_mapping
		return ret


# class Data(str):
# 	classes: list = []
#
# 	def __new__(cls, *args, **kwargs):
# 		if not cls.classes:
# 			cls.classes = cls.__subclasses__()
# 		thread_con = update_connection()
# 		for table in kwargs["tables"]:
# 			print(args[0], table)
#
# 		for cl in cls.classes:
# 			print(cl.__name__)
# 		raise RuntimeError("end of test")
#
# 	def __init__(self, _me: str, tables = None):
# 		self.me = _me
# 		self.tables = tables
#
# 	def __repr__(self):
# 		return self.me
#
# 	def __str__(self):
# 		return self.me
#
#
# class Users(Data):
# 	pass
#
#
# class Guilds(Data):
# 	pass

ARRAY_OPS = [
	"$",
	"S[]",
	"$addToSet",
	"$pop",
	"$pull",
	"$push",
	"$pullAll"
]


class ThreadCon:
	threads = {}

	def __init__(self, thread: threading.Thread, con: sqlite3.Connection, cur: sqlite3.Cursor):
		self.thread = thread
		self.con = con
		self.cur = cur
		self.threads[thread] = self

	@classmethod
	def get_con(cls, thread: threading.Thread):
		return cls.threads.get(thread)

	def commit(self):
		self.con.commit()


def update_connection() -> ThreadCon:
	if thread_con := ThreadCon.get_con(thread := threading.current_thread()):
		return thread_con
	else:
		con = sqlite3.connect(DATABASE)
		con.row_factory = sqlite3.Row
		cur = con.cursor()
		return ThreadCon(thread, con, cur)


class Table(sql.Table):
	tables = {}
	
	def __hash__(self):
		return hash("Table" + self._name)

	def __new__(cls, data: str, from_schema = False):
		if from_schema:
			name, columns, foreign_keys = cls.from_schema(data)
			new_data = {
				"name": name,
				"columns": columns,
				"foreign_keys": foreign_keys
			}
		else:
			new_data = {
				"name": data,
			}

		if new_data["name"] in cls.tables:
			table = cls.tables[new_data["name"]]
			if str(table)[:-1] != data:
				table.__init__(new_data, from_schema)
		else:
			table = super().__new__(cls)
			cls.__init__(table, new_data, from_schema)
			cls.tables[new_data["name"]] = table
		return table

	def __init__(self, data, from_schema = False):
		if isinstance(data, str):
			return

		super().__init__(data["name"])

		if from_schema:
			columns = data["columns"]
			foreign_keys = data["foreign_keys"]
			func = (lambda x: "put_" + x.lower())
			for real_name, _type in columns:
				# print(name)
				_type = re.sub(r"\d+", "", _type)
				# print(_type)
				if len(splitted := _type.split(" ", 1)) > 1:
					_type = [splitted[0], True]
				else:
					_type = [_type, False]
				getattr(self, func(_type[0]))(real_name, _type[1])
			if foreign_keys:
				for foreign_key in foreign_keys:
					self.set_foreign_key(foreign_key[0], foreign_key[1])
		# print(self)

	def __eq__(self, other):
		return str(self) == str(other)

	@classmethod
	def from_schema(cls, data: str):
		# print(data)
		data = data.replace("CREATE TABLE ", "")
		name = re.search("[A-Za-z_0-9]+", data).group()
		# print(name)
		info = re.search(r"\((.*)\)$", data).group(1)
		# else:
		foreign = []
		ret = []
		for el in info.split(", "):
			if not el.startswith("["):
				temp = el.split(" ", 1)
			else:
				temp = re.search(r"(\[.*]) (.*)", el).groups()
			if "REFERENCES" in (val := temp[1]) and "FOREIGN" not in temp:
				temp2 = val.split()
				temp = [temp[0], temp2[0]]
				foreign.append([temp[0], temp2[-1]])
			elif "FOREIGN" in el:
				# temp = re.findall(r"(.*)?\(.*?\)", info)
				temp = re.findall(r"((?<=\s\().+?(?=\))|(?<=\s)\S+\(.*?\))", el)
				# foreign = []
				for val in zip(temp[::2], temp[1::2]):
					foreign.append(val)
				continue
				# info = re.sub(", FOREIGN .*", "", info)
			ret.append(temp)
		# print("return from schema parser\n", name, ret, foreign)
		return name, ret, foreign

	def __getattr__(self, item):
		if item != "shape":
			pass
			# print("================ Table", item, "================")
		return super().__getattribute__(item)

	def rec_table(self, thread_con, data):
		func = (lambda x: "put_" + x.__class__.__name__.lower())
		for column_orig, value in data:
			if column_orig in self._columns:
				continue

			if isinstance(value, dict):
				pass
			elif isinstance(value, list):
				pass
			else:
				getattr(self, func(value))(column_orig)
				continue
			
			column, foreign_table, _ = column_orig.real()

			SQL.get_instance().get_collection(foreign_table)
			self.put_int(column)
			self.set_foreign_key(column, f"{foreign_table}(id_)")


		# SQL.get_instance().update_tables()
		try:
			thread_con.cur.execute(str(self))
			thread_con.commit()
		except Exception as e:
			raise e
		SQL.update_tables()
		return self

	def update_table(self, thread_con, data):
		# print("="*50 + f"\nupdate {self._name} with {data}\n" + "="*50)
		thread_con.cur.execute(f"PRAGMA table_info({self._name})")
		existing = [row[1] for row in thread_con.cur.fetchall()]
		# ref = list(filter(lambda x: x[0] in existing, data))
		new_data = list(filter(
			lambda x: (x[0] if not (x[0].startswith("[") and x[0].endswith("]")) else x[0][1:-1]) not in existing,
			data))
		# print("existing", existing)
		# print("ref", ref)
		# print("new_data", new_data)
		script = ""
		for column, value in new_data:
			# print("column&value", column, value)
			if isinstance(value, dict):
				# if re.search(r"\d", column):
				# 	col = "EL"
				# else:
				# 	col = column
				column, col, more = column.real()
				SQL.get_instance().get_collection(col)
				# print(table)
				# ret = table.insert_one(value)
				stmt = f"ALTER TABLE {self._name} ADD {column} {sql.Datatypes.bigint} REFERENCES {col}(id_);"
				script += stmt
				# print(stmt)
				# thread_con.cur.execute(stmt)
				# thread_con.con.commit()
				# print("updated with dict val")
			elif isinstance(value, list):
				raise RuntimeError("list value", value)
			else:
				_type = getattr(sql.Datatypes, value.__class__.__name__)
				if isinstance(_type, typing.Callable):
					_type = _type()
				stmt = f"ALTER TABLE {self._name} ADD {column} {_type};"  # todo merge into one statement if no dicts or list as values exist
				script += stmt
				# print("stmt", stmt)
				# thread_con.cur.execute(stmt)
				# thread_con.con.commit()
		thread_con.cur.executescript(script)
		thread_con.con.commit()
		SQL.update_tables()
		return self

	def check_and_fix_integrity(self, thread_con, stmt, data, upsert = True, params = None):
		if params is None:
			params = []
		try:
			# print(stmt)
			thread_con.cur.execute(stmt, params)

		except sqlite3.OperationalError as e:
			if "no such column" in str(e) and upsert:
				if len(self._columns) == 1:
					# print(f"recreating table {self._name}")
					thread_con.cur.execute(f"DROP TABLE {self._name};")
					thread_con.commit()
					self.rec_table(thread_con, data)
				else:
					# print(f"adding column(s) to table {self._name}")
					self.update_table(thread_con, data)
					# thread_con.cur.execute(stmt)
				# print(self)
			elif "no such table" in str(e) and upsert:
				self.rec_table(thread_con, data)
			else:
				raise e

	@classmethod
	def fix_list(cls, data: list, info):

		if data:
			base = type(data[0])
			for el in data[:]:
				if not isinstance(el, base):
					idx = data.index(el)
					temp = data.pop(idx)
					if base == dict:
						val = {"__SINGLE_ELEMENT__": temp}
					elif base == list:
						val = ["__SINGLE_ELEMENT__", temp]
					else:
						val = temp
					data.insert(idx, val)

		new_data = SQLDataObj({})
		for idx, el in enumerate(data):
			if isinstance(el, dict):
				# new_data[f"EL_{idx}"] = cls.fix_dict(el, info)
				if isinstance(el, SQLDataObj) and el.fixed:
					continue
				el = SQLDataObj(el)
				new_el = cls.fix_dict(el, info)
				new_el.fixed = True
				d = True
			elif isinstance(el, list):
				# new_data[f"EL_{idx}"] = cls.fix_list(el, info)
				new_el = cls.fix_list(el, info)
				new_el.fixed = True
				d = True
			elif el is None:
				# new_data[f"EL_{idx}"] = "None"
				new_el = "None"
				d = False
			else:
				# new_data[f"EL_{idx}"] = el
				new_el = el
				d = False
				
			new_data[(idx, el)] = new_el
			if d and new_el.get("REFS_") is None:
				new_el["REFS_"] = 0

		return new_data

	@classmethod
	def fix_dict(cls, data: dict, info, extra = None):
		data = typing.cast(SQLDataObj, data)
		data.pop("_id", None)
		for key, val in list(data.items()):
			if key.startswith("$"):
				temp = data.pop(key)
				if key in ARRAY_OPS:
					for old_key in list(temp.keys()):
						new_key = old_key if "_LIST" in old_key else f"{old_key}_LIST"
						temp[new_key] = temp.pop(old_key)
				info[key] = list(temp.keys())
				data.update(temp.items())
				data.key_mapping.update(temp.key_mapping)
			elif "." in key and key != ".":
				temp = key.split(".", 1)
				if not temp[0] or not temp[1] or not cls.tables.get(temp[1]):
					continue
				data[temp[0]] = {temp[1]: data.pop(key)}
		# print(data)

		for key, val in list(data.items()):
			if isinstance(val, (tuple, set)):
				raise TypeError(f"{type(val)} not supported!")
			elif isinstance(val, dict):
				if isinstance(val, SQLDataObj) and val.fixed:
					continue
				data.pop(key)
				val = SQLDataObj(val)
				res = cls.fix_dict(val, info)
				res.fixed = True
				d = True
			elif isinstance(val, list):
				data.pop(key)
				for k, lis in info.items():
					if key in lis:
						info[k][info[k].index(key)] = key
				res = cls.fix_list(val, info)
				res.fixed = True
				d = True
			elif val is None and key != "id_":
				res = "None"
				d = False
			else:
				data.pop(key)
				res = val
				d = False

			data[(key, val)] = res
			if d and res.get("REFS_") is None:
				res["REFS_"] = 0
		return data

	@staticmethod
	def fix_data(func):
		"""
		Walk data to turn lists in dicts or json
		"""

		def wrapper(*args, **kwargs):
			info: dict[str, list] = kwargs.get("info", {})
			# print(update)
			args = list(args)
			for idx, el in enumerate(args):
				if isinstance(el, dict):
					if (isinstance(el, SQLDataObj) and el.fixed) or "id_" in el:
						continue
					el = SQLDataObj(el)
					Table.fix_dict(el, info)
					el.fixed = True
					args[idx] = el
			# if kwargs:
			if info:
				kwargs.update({"info": info})
			ret = func(*args, **kwargs)
			return ret
		return wrapper

	@classmethod
	def normalize(cls, data: dict, ref: dict = None):

		def fix_dict(_data, temp, key):
			temp.pop("REFS_")
			walk(temp, temp)
			if key.endswith("_LIST"):
				_data.pop(key)
				key = key[:-len("_LIST")]
				temp = list(temp.values())
			_data[key] = temp

		def walk(_data, _ref):
			for key, val in list(_data.items()):
				if _data.get(key) is None:
					_data.pop(key)
				elif val != (temp := _ref.get(key)):
					if isinstance(temp, dict):
						fix_dict(_data, temp, key)
				elif isinstance(val, dict):
					fix_dict(_data, val, key)

		walk(data, ref)

	@fix_data
	def update(
		self,
		where: dict,
		data: dict,
		info: dict[str, list[str]]|None = None,
		upsert = False
	):
		data = typing.cast(SQLDataObj, data)
		if not info:
			info = {}
		thread_con = update_connection()
		where = list(zip(*where.items()))
		where_stmt = f"WHERE {'=? and '.join(where[0])}=?" if where else ""
		find = f"SELECT * FROM {self._name} {where_stmt};"
		self.check_and_fix_integrity(thread_con, find, data.items(), upsert, where[1] if where else [])
		res = thread_con.cur.fetchone()
		if not res:
			if not upsert:
				raise LookupError(f"Can't update {self._name} as no entry matching '{where_stmt}' with {where[1]} could be found!")
			else:
				return self.insert_one(data)
		else:
			res = dict(res)
		_set = info.get("$set", [])
		to_set = "=?,".join([data.key_mapping.get(k, k) for k in _set]) + "=?" if _set else ""

		for el in [data.key_mapping.get(k, "") for k in info.get("$setOnInsert", [])]:
			data.pop(el)
		if to_set:
			stmt = f"UPDATE {self._name} SET {to_set} {where_stmt}"
			values = []
			update = []
			for key, value in data.items():
				if isinstance(value, dict):
					key, col_key, more = key.real()
					table: Table = SQL.get_instance().get_collection(col_key)
					temp = table.find_one(value)
					val = res.get(key.strip("[]"))
					if not temp:
						value.pop("REFS_")
						table.update_one({"id_": val}, {"$set": value}, upsert = True)
						to_append = val
					elif (to_append := temp.get("id_")) != val:
						table.inc_refs({"id_": to_append})

				elif isinstance(value, list):
					raise RuntimeError(value)
				else:
					to_append = value
				if key not in where:
					update.append(to_append)
			update.extend(where[1])
			# print("statement & values", stmt, [*values, *update])
			ret = thread_con.cur.execute(stmt, [*values, *update])
			thread_con.commit()
		else:
			print("xxxxxxxxx")
		return ret

	@fix_data
	def update_one(
		self,
		_filter: dict,
		_update: dict,
		info: dict[str, list[str]],
		upsert = False
	):
		thread_con = update_connection()
		# print("="*50 + f"\ntrying to update {self._name} by {_filter} with {_update} and {info}\n" + "="*50)
		data = [*_filter.items(), *_update.items()]
		stmt = f"SELECT {','.join(set(list(zip(*data))[0]))} FROM {self._name};"
		self.check_and_fix_integrity(thread_con, stmt, data, upsert)
		self.update(_filter, _update, info = info, upsert = upsert)
		return self

	@fix_data
	def insert(self, data: dict) -> int:
		thread_con = update_connection()
		values = []
		for key, val in data.items():
			if isinstance(val, dict):
				column, foreign_table, more = key.real()
				table: Table = SQL.get_instance().get_collection(foreign_table)
				if not (check := table.find_one(val)):
					res = table.insert_one(val)
				else:
					res = check["id_"]
				table.inc_refs({"id_": res})
			elif isinstance(val, list):
				table = SQL.get_instance().get_collection(key)
				values = dict(map(lambda x: ("EL_" + str(x[0]), x[1]), enumerate(val)))
				if not (check := table.find_one(values)):
					res = table.insert_one(values)
				else:
					res = check["id_"]
				# raise RuntimeError(val)
			else:
				res = val
			values.append(res)
		stmt = f"INSERT INTO {self._name}({','.join(data.keys())}) VALUES({','.join(['?'] * len(values))});"
		ret = thread_con.cur.execute(stmt, values)
		thread_con.commit()
		temp = self.find_one({"id_": ret.lastrowid}, {"id_": True})
		ret = temp["id_"]
		return ret

	@fix_data
	def insert_one(self, to_insert: dict):
		thread_con = update_connection()
		# print("="*50 + f"\ntrying to insert {to_insert} in {self._name}\n" + "="*50)
		data = to_insert.items()

		stmt = f"SELECT {','.join(list(zip(*data))[0])} FROM {self._name};"
		self.check_and_fix_integrity(thread_con, stmt, data)
		return self.insert(to_insert)

	@fix_data
	def find(
		self,
		_filter: dict = None,
		_projection: dict = None,
		limit: int = None,
		_info: dict = None
	):
		if not _filter:
			_filter = {}
			clear_refs = True
		else:
			clear_refs = False
		if _filter.get("REFS_") is not None:
			_filter = _filter.copy()
			_filter.pop("REFS_")
			if not _filter:
				return []
		thread_con = update_connection()
		# print("="*50 + f"\ntrying to find {_filter} in {self._name}\n" + "="*50)
		if not _filter:
			thread_con.cur.execute(f"SELECT * from {self._name};")
			results = [SQLDataObj(dict(r)) for r in thread_con.cur.fetchall()[:limit]]
		else:

			# print(_filter, _projection, limit)
			search = {}
			for key, val in list(_filter.items()):
				if isinstance(val, dict):
					key, foreign_table, more = key.real()
					table = SQL.get_instance().get_collection(foreign_table)
					val = table.find_one(val, {"id_": True})
					val = val["id_"] if val else ''
				if val is not None:
					search[key] = val
				else:
					pass
			if not search:
				return []
			orig_data = list(_filter.items())
			# data = list(search.items())
			# stmt = f"SELECT * from {self._name} WHERE " \
			# 	f"{' AND '.join([' = '.join([item[0], repr(item[1])]) for item in data])};"
			where = list(zip(*search.items()))
			where_stmt = f"WHERE {'=? and '.join(where[0])}=?" if where else ""
			stmt = f"SELECT * FROM {self._name} {where_stmt};"
			self.check_and_fix_integrity(thread_con, stmt, orig_data, params = where[1] if where else [])
			temp = thread_con.cur.fetchall()[:limit]
			results = [SQLDataObj(dict(r)) for r in temp]
		# print("results of find", results)
		if clear_refs:
			results = list(filter(lambda x: not x.get("REFS_"), results))
		if results and (temp := list(filter(lambda x: any(y in x for y in self._foreign_keys), results))):
			for temp_res in temp:
				# print(temp_res)
				for key, val in temp_res.items():
					if val is None or key not in self._foreign_keys or (key not in [k for k, v in _projection.items() if v] if _projection else False):
						continue
					# if re.search(r"\d", key):
					# 	col_key = "EL"
					# else:
					# 	col_key = key
					key, col_key, more = key.real()
					table: Table = SQL.get_instance().get_collection(col_key)
					if table:
						res = table.find_one({"id_": val}, _projection)
						if res:
							res.pop("id_")
							res.pop("REFS_", None)
						# for result in results:
						t = res.get(col_key, res)
						temp_res[key] = "None" if t is None else t
				# print("results of find after adapting dict", results)
		for result in results:
			if _projection:
				temp = set(result.keys()).difference(_projection.keys())
				for key in temp:
					result.pop(key)
			for key, val in list(result.items()):
				if val is None:
					result.pop(key)
				elif key.strip("[]").endswith("_LIST"):
					result.pop(key)
					if isinstance(val, dict):
						if test := val.get("__SINGLE_ELEMENT__"):
							val = test
						else:
							val = list(val.values())
					elif isinstance(val, list):
						if val[0] == "__SINGLE_ELEMENT__":
							val = val[1]
					else:
						if hasattr(val, "values"):
							val = list(val.values())
						else:
							val = []
					key = key.strip("[]")[:-len("_LIST")]
					result[key] = val
				elif not key.endswith("_") and ((temp := key.real()) and temp[0] == temp[1] or key.strip("[]").endswith("_DICT")):
					result.pop(key)
					key = key.strip("[]").rsplit("_", 1)[0]
					result[key] = val
				if val == "None":
					result[key] = None

		# print("results after projection applied", results)
		return results

	@fix_data
	def find_one(
		self,
		_filter: dict = None,
		_projection: dict = None,
		_info: dict = None
	):
		ret = self.find(_filter, _projection, 1, _info = _info)
		return ret[0] if ret else None

	def inc_refs(self, _filter):
		thread_con = update_connection()
		where = list(zip(*_filter.items()))
		where_stmt = f"WHERE {'=? and '.join(where[0])}=?" if where else ""
		stmt = f"UPDATE {self._name} SET REFS_=REFS_+1 {where_stmt}"
		thread_con.cur.execute(stmt, where[1])

	def dec_refs(self, _filter):
		if _filter.get("REFS_") is not None:
			_filter.pop("REFS_")
		thread_con = update_connection()
		where = list(zip(*_filter.items()))
		where_stmt = f"WHERE {'=? and '.join(where[0])}=?" if where else ""
		stmt = f"UPDATE {self._name} SET REFS_=REFS_-1 {where_stmt} RETURNING *"
		ret = thread_con.cur.execute(stmt, where[1])
		temp = dict(next(ret))
		if not temp["REFS_"]:
			self.delete(_filter)

	def delete(
		self,
		_filter: dict
	):
		orig_filter = _filter.copy()
		_filter = self.fix_dict(_filter, {})
		thread_con = update_connection()
		# stmt = f"DELETE FROM {self._name} WHERE {'=? and '.join(_filter.keys())}=? RETURNING *;"

		where = list(zip(*_filter.items()))
		where_stmt = f"WHERE {'=? and '.join(where[0])}=?" if where else ""
		stmt = f"DELETE FROM {self._name} {where_stmt} RETURNING *;"

		values = []
		for key, val in _filter.items():
			if isinstance(val, dict):
				key, col_key, more = key.real()
				table: Table = SQL.get_instance().get_collection(col_key)
				if table:
					temp = table.find_one(val)
					if temp:
						val = temp["id_"]
						table.dec_refs({"id_": val})
					else:
						val = orig_filter[key]
						table.dec_refs({"id_": val})
				else:
					raise RuntimeError("Why are we here?!")
			elif isinstance(val, list):
				table: Table = SQL.get_instance().get_collection(key)
				if table:
					table.dec_refs({"id_": val})
				else:
					raise RuntimeError("Why are we here?!")
				values.append(val)
			# elif isinstance(val, str):
			# 	val = f"'{val}'"
			values.append(val)
		ret = thread_con.cur.execute(stmt, values)
		to_return = dict(next(ret))
		thread_con.commit()
		return to_return

	@fix_data
	def delete_one(
		self,
		_filter: dict
	):
		new_filter = self.find_one(_filter)
		ret = self.delete(new_filter)
		Table.normalize(ret, new_filter)
		return ret


class SQL:
	_instance = None

	def __new__(cls):
		if not cls._instance:
			cls._instance = super().__new__(cls)
		return cls._instance

	def __init__(self):
		self.tables: dict[str, Table] = {}
		self.update_tables()
		
	def dump(self):
		pass

	@classmethod
	def get_instance(cls):
		return cls._instance

	@classmethod
	def update_tables(cls):
		# print("UPDATING INTERNAL TABLES")
		instance = cls.get_instance()
		thread_con = update_connection()
		thread_con.cur.execute("SELECT * FROM sqlite_master WHERE type='table';")
		for table in thread_con.cur.fetchall():
			# print("found", table)
			instance.tables[table[1]] = Table(table[-1], from_schema = True)
		# print("tables", self.tables)

	def __getattr__(self, item):
		if item != "shape":
			pass
			# print("================ SQL", item, "================")
		return self

	def get_collection(self, name):
		if name not in self.tables:
			thread_con = update_connection()
			# print("================ make table", name, "================")
			table = Table(name)
			thread_con.cur.execute(str(table))
			self.update_tables()
			# self.tables[name] = table
			# print(table)
		else:
			# print("================ get table", name, "================")
			table = self.tables[name]
		return table


class Mongo:
	__slots__ = ["db", "sql"]

	def __new__(cls, sql_fallback):
		instance = super().__new__(cls)
		try:
			client = MongoClient(serverSelectionTimeoutMS = 5000)
			client.admin.command("ping")
			instance.__setattr__("db", client.get_database(name = DB_INSTANCE))
			instance.__setattr__("sql", sql_fallback)
			instance._update()
		except errors.ConnectionFailure:
			print("mongodb connection failure, using SQL")
			instance.__setattr__("db", sql_fallback)
		# instance = super().__new__(cls, sql)
		return instance

	def _update(self):
		if not isinstance(self.db, pymongo.database.Database):
			return
		for table in self.sql.tables.values():
			print(table)
			print("\t", table.find())

	def __getattr__(self, item):
		return getattr(self.db, item)

	def dump(self):
		if not isinstance(self.db, pymongo.database.Database):
			return
		for coll in self.list_collection_names():
			print(coll)
			t: Table = SQL.get_instance().get_collection(coll)
			c: pymongo.collection.Collection = getattr(self, coll)
			found = list(c.find())
			for data in found:
				data.pop("_id", None)
				query = {}
				query.update(data)
				for key, val in data.items():
					if type(val) in (dict, list, tuple, set):
						query.pop(key)
				# if not data.get("name") == "GDM":
				# 	continue
				t.update(query, {"$set": data}, upsert = True)
				# break


class DB:
	def __init__(self):
		self.db = Mongo(SQL())

	def __getattr__(self, item):
		return getattr(self.db, item)


def get_db() -> pymongo.database.Database:
	db_obj = ...
	try:
		db_obj = DB()
		print(db_obj.db)
	except sqlite3.OperationalError:
		pass
	return db_obj


db = get_db()


def main(_db):
	# db.dump()
	# coll = db.get_collection("MorseConversions")
	# coll2: Table = db.sql.get_collection("MorseConversions")
	# data = coll2.find()
	# [el.pop("id_") for el in data]
	# coll.insert_many(({"name": "encrypt", "data": data[0]}, {"name": "decrypt", "data": data[1]}))
	_db = typing.cast(DB, _db)
	coll = _db.sql.get_collection("test")
	data = {
		"somefloat": 1.2,
		"someint": 1,
		"somelist": ["a", "b", 42, ["c", 0, None]],
		"somestring": "xyz",
		"somedict": {
			"k": "l",
			"m": 1
		}
	}
	coll.update(
		{k: v for k, v in data.items() if not (hasattr(v, "__iter__") and not isinstance(v, str))},
		{"$set": data},
		upsert = True
	)
	print(coll.find())
	data["somelist"] = [42, ["c", 0, None]]
	coll.update(
		{k: v for k, v in data.items() if not (hasattr(v, "__iter__") and not isinstance(v, str))},
		{"$set": data},
		upsert = True
	)
	print(coll.find())


if __name__ == '__main__':
	main(db)
