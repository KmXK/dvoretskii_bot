from pathlib import Path

from steward.framework import CommandInput, Feature, FeatureContext, subcommand


class DbFeature(Feature):
    command = "db"
    only_admin = True
    description = "Отправить db.json и db2.json"

    TARGET_CHAT_ID = -1003876657662

    @subcommand("", description="Отправить db.json и db2.json в спецчат")
    async def send_db(self, ctx: FeatureContext, _content: CommandInput):
        if ctx.chat_id != self.TARGET_CHAT_ID:
            return False
        try:
            files = await ctx.repository.export_files()
            await ctx.send_documents(self.TARGET_CHAT_ID, files)
            await ctx.reply("Файлы db.json и db2.json отправлены")
        except FileNotFoundError as e:
            await ctx.reply(f"Отсутствует файл базы: {Path(e.filename).name}", markdown=False)
        except Exception as e:
            await ctx.reply(f"Ошибка при отправке файлов: {e}", markdown=False)
