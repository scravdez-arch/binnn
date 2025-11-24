from flask import Flask, jsonify, request
import requests
import random
import asyncio
import aiohttp
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import time

app = Flask(__name__)

# Rotating User Agents Pool
USER_AGENTS = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36',
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
    'Mozilla/5.0 (X11; Linux x86_64; rv:122.0) Gecko/20100101 Firefox/122.0'
]

def get_random_headers(referer_bin=None):
    """Generate randomized headers to avoid detection"""
    ua = random.choice(USER_AGENTS)
    
    headers = {
        'accept': '*/*',
        'accept-language': 'en-US,en;q=0.9',
        'priority': 'u=1, i',
        'sec-ch-ua': '"Chromium";v="142", "Not_A Brand";v="99"',
        'sec-ch-ua-mobile': '?0',
        'sec-ch-ua-platform': '"Windows"' if 'Windows' in ua else '"macOS"' if 'Mac' in ua else '"Linux"',
        'sec-fetch-dest': 'empty',
        'sec-fetch-mode': 'cors',
        'sec-fetch-site': 'same-origin',
        'user-agent': ua
    }
    
    if referer_bin:
        headers['referer'] = f'https://pulse.pst.net/bin/{referer_bin}'
    
    return headers

async def check_bin_async(session, bin_number, semaphore):
    """Async check single bin with semaphore for rate limiting"""
    async with semaphore:
        try:
            url = f'https://pulse.pst.net/api/bins/{bin_number}'
            headers = get_random_headers(bin_number)
            
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as response:
                if response.status == 200:
                    data = await response.json()
                    return {
                        'bin': bin_number,
                        'status': 'success',
                        'data': data
                    }
                else:
                    return {
                        'bin': bin_number,
                        'status': 'error',
                        'error': f'HTTP {response.status}'
                    }
        except asyncio.TimeoutError:
            return {
                'bin': bin_number,
                'status': 'error',
                'error': 'Timeout'
            }
        except Exception as e:
            return {
                'bin': bin_number,
                'status': 'error',
                'error': str(e)
            }

async def check_bins_concurrent(bins, concurrent_limit=20):
    """Check multiple bins concurrently with rate limiting"""
    semaphore = asyncio.Semaphore(concurrent_limit)
    
    async with aiohttp.ClientSession() as session:
        tasks = [check_bin_async(session, bin_num, semaphore) for bin_num in bins]
        results = await asyncio.gather(*tasks)
        return results

def check_bins_sync(bins, concurrent_limit=20):
    """Synchronous wrapper for async bin checking"""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        results = loop.run_until_complete(check_bins_concurrent(bins, concurrent_limit))
        return results
    finally:
        loop.close()

@app.route('/')
def home():
    """API documentation endpoint"""
    return jsonify({
        'service': 'Fast Bin Checker API',
        'version': '2.0',
        'features': [
            'Concurrent requests (up to 100 bins)',
            'Rotating user agents',
            'Fast parallel processing',
            'Configurable concurrency limit'
        ],
        'endpoints': {
            '/check/<bin_number>': 'Check a single BIN',
            '/check/bulk': 'Check multiple BINs (POST with JSON array)',
        },
        'example_bulk': {
            'method': 'POST',
            'url': '/check/bulk',
            'body': {
                'bins': ['462539', '123456', '789012'],
                'concurrent_limit': 20
            }
        }
    })

@app.route('/check/<bin_number>')
def check_bin(bin_number):
    """Check a single BIN number"""
    try:
        url = f'https://pulse.pst.net/api/bins/{bin_number}'
        headers = get_random_headers(bin_number)
        
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code == 200:
            return jsonify({
                'bin': bin_number,
                'status': 'success',
                'data': response.json(),
                'timestamp': datetime.now().isoformat()
            })
        else:
            return jsonify({
                'bin': bin_number,
                'status': 'error',
                'error': f'HTTP {response.status_code}',
                'timestamp': datetime.now().isoformat()
            }), response.status_code
    except Exception as e:
        return jsonify({
            'bin': bin_number,
            'status': 'error',
            'error': str(e),
            'timestamp': datetime.now().isoformat()
        }), 500

@app.route('/check/bulk', methods=['POST'])
def check_bulk():
    """Check multiple BIN numbers concurrently (up to 100)"""
    try:
        data = request.get_json()
        
        if not data or 'bins' not in data:
            return jsonify({
                'status': 'error',
                'error': 'Missing "bins" array in request body'
            }), 400
        
        bins = data.get('bins', [])
        concurrent_limit = data.get('concurrent_limit', 20)  # Default 20 concurrent requests
        
        if not isinstance(bins, list):
            return jsonify({
                'status': 'error',
                'error': '"bins" must be an array'
            }), 400
        
        if len(bins) > 100:
            return jsonify({
                'status': 'error',
                'error': 'Maximum 100 bins per request'
            }), 400
        
        if concurrent_limit > 50:
            concurrent_limit = 50  # Cap at 50 to avoid overwhelming the server
        
        start_time = time.time()
        results = check_bins_sync(bins, concurrent_limit)
        elapsed_time = time.time() - start_time
        
        success_count = sum(1 for r in results if r['status'] == 'success')
        error_count = len(results) - success_count
        
        return jsonify({
            'status': 'success',
            'total': len(results),
            'success': success_count,
            'errors': error_count,
            'elapsed_seconds': round(elapsed_time, 2),
            'bins_per_second': round(len(results) / elapsed_time, 2),
            'results': results,
            'timestamp': datetime.now().isoformat()
        })
    
    except Exception as e:
        return jsonify({
            'status': 'error',
            'error': str(e)
        }), 500

@app.route('/health')
def health():
    """Health check endpoint for Render"""
    return jsonify({'status': 'healthy', 'timestamp': datetime.now().isoformat()})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
