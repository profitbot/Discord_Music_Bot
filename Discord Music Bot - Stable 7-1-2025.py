import os
import discord
from discord.ext import commands
from discord import app_commands
from dotenv import load_dotenv
import yt_dlp
from collections import deque
import asyncio

# Load Discord bot token from .env or direct
load_dotenv()
TOKEN = "token-goes-here"

# Song queue: one per guild
SONG_QUEUES = {}

async def search_ytdlp_async(query, ydl_opts):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: _extract(query, ydl_opts))

def _extract(query, ydl_opts):
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(query, download=False)

# Discord setup
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"{bot.user} is online and ready!")

@bot.tree.command(name="skip", description="Skips the current playing song")
async def skip(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc and (vc.is_playing() or vc.is_paused()):
        vc.stop()
        await interaction.response.send_message("⏭️ Skipped the current song.")
    else:
        await interaction.response.send_message("Not playing anything to skip.")

@bot.tree.command(name="pause", description="Pause the currently playing song.")
async def pause(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc:
        return await interaction.response.send_message("I'm not in a voice channel.")
    if not vc.is_playing():
        return await interaction.response.send_message("Nothing is currently playing.")
    vc.pause()
    await interaction.response.send_message("⏸️ Playback paused!")

@bot.tree.command(name="resume", description="Resume the currently paused song.")
async def resume(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc:
        return await interaction.response.send_message("I'm not in a voice channel.")
    if not vc.is_paused():
        return await interaction.response.send_message("I’m not paused right now.")
    vc.resume()
    await interaction.response.send_message("▶️ Playback resumed!")

@bot.tree.command(name="stop", description="Stop playback and clear the queue.")
async def stop(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc or not vc.is_connected():
        return await interaction.response.send_message("I'm not connected to any voice channel.")
    guild_id_str = str(interaction.guild_id)
    if guild_id_str in SONG_QUEUES:
        SONG_QUEUES[guild_id_str].clear()
    if vc.is_playing() or vc.is_paused():
        vc.stop()
    await vc.disconnect()
    await interaction.response.send_message("⏹️ Stopped playback and disconnected!")

@bot.tree.command(name="play", description="Play a song (YouTube link or search term)")
@app_commands.describe(song_query="YouTube link or search term")
async def play(interaction: discord.Interaction, song_query: str):
    await interaction.response.defer()
    voice_channel = getattr(interaction.user.voice, "channel", None)
    if voice_channel is None:
        await interaction.followup.send("❗ You must be in a voice channel.")
        return

    vc = interaction.guild.voice_client
    if vc is None:
        vc = await voice_channel.connect()
    elif voice_channel != vc.channel:
        await vc.move_to(voice_channel)

    ydl_options = {
        "format": "bestaudio/best/worst",
        "noplaylist": True,
        "youtube_include_dash_manifest": False,
        "youtube_include_hls_manifest": False,
    }

    # Use direct URL if present, otherwise search
    if song_query.strip().startswith("http"):
        query = song_query.strip()
    else:
        query = "ytsearch1:" + song_query

    try:
        results = await search_ytdlp_async(query, ydl_options)
        # yt-dlp returns different things for search vs direct URL
        if 'entries' in results:
            tracks = results['entries']
        else:
            tracks = [results]
    except Exception as e:
        await interaction.followup.send(f"❌ Failed to extract audio: {e}")
        return

    if not tracks:
        await interaction.followup.send("❗ No results found.")
        return

    first_track = tracks[0]
    audio_url = first_track.get("url")
    title = first_track.get("title", "Untitled")

    guild_id = str(interaction.guild_id)
    if SONG_QUEUES.get(guild_id) is None:
        SONG_QUEUES[guild_id] = deque()
    SONG_QUEUES[guild_id].append((audio_url, title))

    if vc.is_playing() or vc.is_paused():
        await interaction.followup.send(f"➕ Added to queue: **{title}**")
    else:
        await interaction.followup.send(f"🎵 Now playing: **{title}**")
        await play_next_song(vc, guild_id, interaction.channel)

async def play_next_song(vc, guild_id, channel):
    if SONG_QUEUES[guild_id]:
        audio_url, title = SONG_QUEUES[guild_id].popleft()
        ffmpeg_options = {
            "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
            "options": "-vn",
        }
        source = discord.FFmpegOpusAudio(audio_url, **ffmpeg_options)
        def after_play(error):
            if error:
                print(f"Error playing {title}: {error}")
            asyncio.run_coroutine_threadsafe(play_next_song(vc, guild_id, channel), bot.loop)
        vc.play(source, after=after_play)
        asyncio.create_task(channel.send(f"🎵 Now playing: **{title}**"))
    else:
        # No more songs; just stay connected and idle.
        pass


bot.run(TOKEN)
