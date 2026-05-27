import re
import urllib.request
import urllib.parse
import json
from youtube_transcript_api import YouTubeTranscriptApi
from ai_client import call_gemini_json
from telegram_client import tg_send
from utils import esc
from config import log

def get_video_id(url: str):
    # Match youtu.be/ID or youtube.com/watch?v=ID or shorts/ID
    match = re.search(r"(?:v=|\/)([0-9A-Za-z_-]{11}).*", url)
    return match.group(1) if match else None

def search_yt_advanced(query, limit=2):
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        html = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        
        match = re.search(r'var ytInitialData = (\{.*?\});</script>', html)
        if not match:
            return []
            
        data = json.loads(match.group(1))
        results = []
        
        contents = data['contents']['twoColumnSearchResultsRenderer']['primaryContents']['sectionListRenderer']['contents'][0]['itemSectionRenderer']['contents']
        for item in contents:
            if 'videoRenderer' in item:
                vr = item['videoRenderer']
                vid = vr['videoId']
                title = vr['title']['runs'][0]['text']
                published = vr.get('publishedTimeText', {}).get('simpleText', '')
                results.append({'id': vid, 'title': title, 'published': published})
                if len(results) >= limit:
                    break
        return results
    except Exception as e:
        log.warning(f"YouTube search failed for query '{query}': {e}")
        return []

def get_yt_transcript_for_ticker(symbol: str, company_name: str, limit=1):
    query = f"تحليل سهم {company_name or ''} {symbol}"
    videos = search_yt_advanced(query, limit=limit)
    items = []
    
    for v in videos:
        try:
            transcript_list = YouTubeTranscriptApi().list(video_id=v['id']).find_transcript(['ar', 'en', 'en-US', 'ar-EG']).fetch()
            text = " ".join([i.text for i in transcript_list])
            if len(text) > 200:  # Only add if we got meaningful text
                items.append({
                    "source": "youtube",
                    "title": f"YouTube: {v['title']}",
                    "link": f"https://www.youtube.com/watch?v={v['id']}",
                    "date": v['published'],
                    "article_excerpt": text
                })
        except Exception as e:
            log.debug(f"Failed to get transcript for {v['id']}: {e}")
            
    return items

def cmd_youtube(chat_id: int, query: str):
    if not query:
        tg_send(chat_id, "Please provide a YouTube URL or a Ticker symbol.")
        return

    # Check if query is a URL
    video_id = get_video_id(query)
    
    if video_id:
        tg_send(chat_id, f"🎥 Fetching transcript for video...")
        try:
            transcript_list = YouTubeTranscriptApi().list(video_id=video_id).find_transcript(['ar', 'en', 'en-US', 'ar-EG']).fetch()
            text = " ".join([i.text for i in transcript_list])
        except Exception as e:
            tg_send(chat_id, f"Failed to get transcript. It might be disabled for this video: {esc(e)}")
            return
    else:
        # Assume it's a ticker or search query
        tg_send(chat_id, f"🔍 Searching YouTube for '{esc(query)}'...")
        videos = search_yt_advanced(f"تحليل سهم {query}", limit=1)
        if not videos:
            tg_send(chat_id, "No relevant videos found.")
            return
            
        v = videos[0]
        video_id = v['id']
        tg_send(chat_id, f"🎥 Found video: {esc(v['title'])}\nFetching transcript...")
        try:
            transcript_list = YouTubeTranscriptApi().list(video_id=video_id).find_transcript(['ar', 'en', 'en-US', 'ar-EG']).fetch()
            text = " ".join([i.text for i in transcript_list])
        except Exception as e:
            tg_send(chat_id, f"Failed to get transcript for {esc(v['title'])}. It might be disabled: {esc(e)}")
            return

    tg_send(chat_id, f"✅ Transcript downloaded ({len(text)} chars). Analyzing with Gemini...")

    prompt = f"""
    You are a senior financial analyst for the Egyptian Exchange (EGX).
    Read this YouTube video transcript and extract the following:
    1. A brief summary of the video's market view.
    2. A list of specific EGX stocks mentioned.
    3. The sentiment (bullish/bearish/neutral) and the analyst's reasoning for each stock.
    4. Any price targets mentioned.

    Transcript:
    {text[:500000]}

    Return ONLY a JSON object with this schema:
    {{
        "summary_ar": "General summary in Arabic",
        "stocks": [
            {{
                "symbol": "TICKER",
                "company_name_ar": "Name",
                "sentiment": "bullish|bearish|neutral",
                "reasoning_ar": "Analyst's reasoning",
                "price_target": "X EGP or null"
            }}
        ]
    }}
    """

    try:
        result = call_gemini_json(prompt, purpose="youtube_analysis")
        if result.get("_error"):
            tg_send(chat_id, f"AI Error: {result['_error']}")
            return

        summary = result.get("summary_ar", "")
        stocks = result.get("stocks", [])

        lines = [
            f"📊 <b>YouTube Analysis</b>",
            f"<b>Summary:</b> {esc(summary)}\n",
            f"<b>Stocks Mentioned:</b>"
        ]

        if not stocks:
            lines.append("No specific EGX stocks mentioned.")
        else:
            for s in stocks:
                icon = "🟢" if s.get("sentiment") == "bullish" else "🔴" if s.get("sentiment") == "bearish" else "⚪"
                lines.append(
                    f"• {icon} <b>{esc(s.get('symbol'))}</b> ({esc(s.get('company_name_ar'))})\n"
                    f"  <i>Reasoning:</i> {esc(s.get('reasoning_ar'))}\n"
                    f"  <i>Target:</i> {esc(s.get('price_target'))}\n"
                )

        lines.append(f"\n<a href='https://www.youtube.com/watch?v={video_id}'>Watch Video</a>")

        # Split large output if needed
        out_str = "\n".join(lines)
        tg_send(chat_id, out_str)

    except Exception as e:
        tg_send(chat_id, f"Analysis failed: {esc(e)}")
