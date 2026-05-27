import re
import urllib.request
import json
from datetime import datetime
from youtube_transcript_api import YouTubeTranscriptApi
from config import log
from db import cache_get, cache_set
import time

# Trusted daily EGX analyst channels
TRUSTED_CHANNELS = [
    "https://www.youtube.com/@faisalbrokerage2265",
    "https://www.youtube.com/@ostoulcapitalgroup5077",
    "https://www.youtube.com/@Pioneersecurities",  # Pioneers (Highly active EGX)
    "https://www.youtube.com/@EGX30"               # Arabic trading community
]

def fetch_channel_videos(channel_url, limit=5):
    import requests
    try:
        url = channel_url.rstrip('/') + "/videos"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept-Language': 'en-US,en;q=0.9',
        }
        r = requests.get(url, headers=headers, timeout=15)
        
        match = re.search(r'var ytInitialData = (\{.*?\});</script>', r.text)
        if not match:
            return []
            
        data = json.loads(match.group(1))
        videos = []
        
        tabs = data.get('contents', {}).get('twoColumnBrowseResultsRenderer', {}).get('tabs', [])
        for tab in tabs:
            if 'tabRenderer' in tab:
                content = tab['tabRenderer'].get('content')
                if content and 'richGridRenderer' in content:
                    items = content['richGridRenderer'].get('contents', [])
                    for item in items:
                        if 'richItemRenderer' in item:
                            vr = item['richItemRenderer']['content'].get('videoRenderer')
                            if vr:
                                videos.append({
                                    'id': vr.get('videoId'),
                                    'title': vr.get('title', {}).get('runs', [{}])[0].get('text', ''),
                                    'published': vr.get('publishedTimeText', {}).get('simpleText', '')
                                })
                                if len(videos) >= limit:
                                    return videos
        return videos
    except Exception as e:
        log.warning(f"Failed to fetch channel {channel_url}: {e}")
        return []
            
        data = json.loads(match.group(1))
        videos = []
        
        # Navigate the complex YouTube JSON structure
        tabs = data.get('contents', {}).get('twoColumnBrowseResultsRenderer', {}).get('tabs', [])
        for tab in tabs:
            if 'tabRenderer' in tab and tab['tabRenderer'].get('selected', False):
                contents = tab['tabRenderer']['content'].get('richGridRenderer', {}).get('contents', [])
                for item in contents:
                    vr = item.get('richItemRenderer', {}).get('content', {}).get('videoRenderer')
                    if vr:
                        videos.append({
                            'id': vr.get('videoId'),
                            'title': vr.get('title', {}).get('runs', [{}])[0].get('text', ''),
                            'published': vr.get('publishedTimeText', {}).get('simpleText', '')
                        })
                        if len(videos) >= limit:
                            return videos
        return videos
    except Exception as e:
        log.warning(f"Failed to fetch channel {channel_url}: {e}")
        return []

def get_hivemind_context(symbol: str, company_name: str) -> str:
    """
    Builds the 'Hivemind' context.
    Instead of just searching for the specific ticker, we look at what our
    trusted daily analysts have said in their most recent videos.
    """
    symbol = symbol.upper()
    cache_key = f"hivemind:yt_context:{symbol}"
    
    # Cache hivemind data for 6 hours so we don't spam transcripts
    cached = cache_get(cache_key)
    if cached:
        return cached

    log.info(f"Building Hivemind context for {symbol}...")
    
    hivemind_data = []
    
    # 1. Broad Search: Search YT specifically for this stock
    query = f"تحليل سهم {company_name or ''} {symbol}"
    try:
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        html = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        match = re.search(r'var ytInitialData = (\{.*?\});</script>', html)
        if match:
            data = json.loads(match.group(1))
            contents = data['contents']['twoColumnSearchResultsRenderer']['primaryContents']['sectionListRenderer']['contents'][0]['itemSectionRenderer']['contents']
            
            # Get the top video
            for item in contents:
                vr = item.get('videoRenderer')
                if vr:
                    vid = vr['videoId']
                    title = vr['title']['runs'][0]['text']
                    
                    try:
                        transcript = YouTubeTranscriptApi().list(video_id=vid).find_transcript(['ar', 'ar-EG', 'en']).fetch()
                        text = " ".join([i.text for i in transcript])
                        if text:
                            hivemind_data.append(f"[DIRECT SEARCH] Video: '{title}' (ID: {vid}). Transcript Excerpt: {text[:2000]}")
                            break # Just take the top one
                    except:
                        pass
    except Exception as e:
        log.debug(f"Hivemind direct search failed for {symbol}: {e}")

    # 2. Daily Channels: Look through the trusted channels' recent videos
    # Note: To avoid downloading 20 transcripts per stock, we only download 
    # the transcript of a daily video if the title mentions the stock, market 
    # update (جلسة), or EGX30.
    
    keywords = [symbol, company_name.split()[0] if company_name else "", "egx", "جلسة", "تاسي", "البورصة", "تحليل"]
    
    for channel in TRUSTED_CHANNELS[:2]: # Limit to top 2 for speed
        recent_videos = fetch_channel_videos(channel, limit=3)
        for v in recent_videos:
            title = v.get('title', '')
            # If the video title looks like a market update or mentions the stock
            if any(k in title.lower() for k in keywords if k):
                try:
                    transcript = YouTubeTranscriptApi().list(video_id=v['id']).find_transcript(['ar', 'ar-EG']).fetch()
                    text = " ".join([i.text for i in transcript])
                    # If the stock is actually mentioned in the audio track
                    if symbol.lower() in text.lower() or (company_name and company_name.split()[0] in text):
                        hivemind_data.append(f"[TRUSTED ANALYST] Video: '{title}' (Age: {v.get('published')}). Transcript Excerpt: {text[:2500]}")
                except Exception:
                    pass

    context_str = "\n\n".join(hivemind_data)
    
    if context_str:
        cache_set(cache_key, context_str, 21600) # Cache for 6 hours
        
    return context_str

if __name__ == "__main__":
    print(get_hivemind_context("TMGH", "طلعت مصطفى"))
