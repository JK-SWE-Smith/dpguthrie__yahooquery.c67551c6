# stdlib
import logging
import os
from concurrent.futures import as_completed
from datetime import datetime
from typing import ClassVar
from urllib import parse

# third party
from requests_futures.sessions import FuturesSession
from tqdm import tqdm

# first party
from yahooquery.constants import (
    CONFIG,
    COUNTRIES,
)
from yahooquery.headless import YahooFinanceHeadless, has_selenium
from yahooquery.session_management import get_crumb, initialize_session
from yahooquery.utils import convert_to_list

logger = logging.getLogger(__name__)


class _YahooFinance:
    CHUNK: ClassVar[int] = 1500

    def __init__(self, **kwargs):
        """
        Initialize Yahoo Finance client.
        
        Parameters
        ----------
        **kwargs : dict
            Keyword arguments including:
            - symbols : str or list
                Symbol(s) to retrieve information for
            - country : str
                Country for query parameters
            - max_workers : int
                Maximum number of workers for async requests
            - progress : bool
                Show progress bar
            - asynchronous : bool
                Use asynchronous requests
            - validate : bool
                Validate symbols
            - premium : bool
                Use premium endpoints
        """
        self._symbols = []
        self._country = None
        self._session = None
        self._crumb = None
        self._invalid_symbols = []
        self._max_workers = kwargs.get('max_workers', 10)
        self._progress = kwargs.get('progress', True)
        self._asynchronous = kwargs.get('asynchronous', True)
        self._validate = kwargs.get('validate', False)
        self._premium = kwargs.get('premium', False)
        
        # Set symbols if provided
        if 'symbols' in kwargs:
            self.symbols = kwargs['symbols']
        
        # Set country if provided
        if 'country' in kwargs:
            self.country = kwargs['country']
        
        # Initialize session
        self._session = initialize_session()
        
        # Get crumb if needed
        if self._asynchronous or self._validate:
            self._crumb = get_crumb(session=self._session)
        
        # Validate symbols if requested
        if self._validate and self._symbols:
            self.validate_symbols()

    @property
    def symbols(self):
        """
        List of symbol(s) used to retrieve information
        """
        return self._symbols

    @symbols.setter
    def symbols(self, symbols):
        """Set the symbols property"""
        self._symbols = convert_to_list(symbols)

    @property
    def country(self):
        """Country property for query parameters"""
        return self._country

    @country.setter
    def country(self, country):
        """Set the country property"""
        if country is not None and country in COUNTRIES:
            self._country = country
        else:
            self._country = None

    @property
    def default_query_params(self):
        """
        Dictionary containing default query parameters that are sent with
        each request.  The dictionary contains four keys:  lang, region,
        corsDomain, and crumb

        Notes
        -----
        The query parameters will default to
        {'lang': 'en-US', 'region': 'US', 'corsDomain': 'finance.yahoo.com'}

        To change the default query parameters, set the country property equal
        to a valid country.
        """
        if self._country and self._country in COUNTRIES:
            return COUNTRIES[self._country].copy()
        return CONFIG.copy()

    def login(self) -> None:
        """Login to Yahoo Finance"""
        self._crumb = get_crumb(session=self._session)

    def _chunk_symbols(self, key, params=None, chunk=None, **kwargs):
        """Chunk symbols for batch requests"""
        if chunk is None:
            chunk = self.CHUNK
        
        symbols_list = self.symbols if isinstance(self.symbols, list) else [self.symbols]
        
        if len(symbols_list) <= chunk:
            return {key: symbols_list}
        
        chunks = {}
        for i in range(0, len(symbols_list), chunk):
            chunk_key = f"{key}_{i // chunk}"
            chunks[chunk_key] = symbols_list[i:i + chunk]
        
        return chunks

    def validate_symbols(self) -> tuple[list[str], list[str]]:
        """Symbol Validation

        Validate existence of given symbol(s) and modify the symbols property
        to include only the valid symbols.  If invalid symbols were passed,
        they will be stored in the `invalid_symbols` property.
        
        Returns
        -------
        tuple[list[str], list[str]]
            Tuple of (valid_symbols, invalid_symbols)
        """
        if not self._symbols:
            return [], []
        
        # Use a small chunk for validation
        params = self._construct_params('validation')
        config = {'endpoint': 'validate', 'params': params}
        
        # Get data for validation
        response = self._get_data('validate', params=params)
        
        valid_symbols = []
        invalid_symbols = []
        
        if response and 'quotes' in response:
            valid_symbols = [q.get('symbol') for q in response['quotes'] if q.get('symbol')]
            invalid_symbols = [s for s in self._symbols if s not in valid_symbols]
        
        self._symbols = valid_symbols
        self._invalid_symbols = invalid_symbols
        
        return valid_symbols, invalid_symbols

    def _format_data(self, obj, dates):
        """Format data"""
        if isinstance(obj, dict):
            return {k: self._format_data(v, dates) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._format_data(item, dates) for item in obj]
        elif isinstance(obj, datetime):
            return obj.strftime('%Y-%m-%d') if dates else obj
        return obj

    def _get_data(self, key, params=None, **kwargs):
        """Get data from Yahoo Finance"""
        config = kwargs.get('config', {})
        response_field = kwargs.get('response_field', key)
        
        urls = self._construct_urls(config, params or {}, **kwargs)
        
        if self._asynchronous:
            return self._async_requests(response_field, urls, params or {}, **kwargs)
        else:
            return self._sync_requests(response_field, urls, params or {}, **kwargs)

    def _construct_params(self, config, params=None):
        """Construct query parameters"""
        default_params = self.default_query_params.copy()
        
        # Add crumb if available
        if self._crumb:
            default_params['crumb'] = self._crumb
        
        # Merge with provided params
        if params:
            default_params.update(params)
        
        return default_params

    def _construct_urls(self, config, params, **kwargs):
        """Construct URL requests"""
        endpoint = config.get('endpoint', '')
        base_url = 'https://query1.finance.yahoo.com'
        
        if isinstance(endpoint, list):
            return [f"{base_url}/{ep}" for ep in endpoint]
        
        return [f"{base_url}/{endpoint}"]

    def _async_requests(self, response_field, urls, params, **kwargs):
        """Make asynchronous requests"""
        results = {}
        
        with FuturesSession(max_workers=self._max_workers) as session:
            futures = {}
            
            for url in urls:
                future = session.get(url, params=params)
                futures[future] = url
            
            if self._progress:
                futures_list = list(futures.keys())
                progress_bar = tqdm(futures_list, desc="Fetching data")
            
            for future in as_completed(futures):
                if self._progress:
                    progress_bar.update(1)
                
                url = futures[future]
                try:
                    response = future.result()
                    if response.status_code == 200:
                        json_data = response.json()
                        validated = self._validate_response(json_data, response_field)
                        if validated:
                            results[url] = self._construct_data(json_data, response_field, **kwargs)
                except Exception as e:
                    logger.warning(f"Request failed for {url}: {e}")
        
        if self._progress:
            try:
                progress_bar.close()
            except:
                pass
        
        return results

    def _sync_requests(self, response_field, urls, params, **kwargs):
        """Make synchronous requests"""
        import requests
        
        results = {}
        
        if self._progress:
            urls = tqdm(urls, desc="Fetching data")
        
        for url in urls:
            try:
                response = self._session.get(url, params=params)
                if response.status_code == 200:
                    json_data = response.json()
                    validated = self._validate_response(json_data, response_field)
                    if validated:
                        results[url] = self._construct_data(json_data, response_field, **kwargs)
            except Exception as e:
                logger.warning(f"Request failed for {url}: {e}")
        
        return results

    def _validate_response(self, response, response_field):
        """Validate response from Yahoo Finance"""
        if response is None:
            return False
        
        if isinstance(response, dict):
            if 'error' in response:
                logger.warning(f"Error in response: {response.get('error')}")
                return False
            
            if response_field in response:
                return True
            
            # Check for common response fields
            for field in ['chart', 'quote', 'search', 'options']:
                if field in response:
                    return True
        
        return True

    def _get_symbol(self, response, params):
        """Extract symbol from response"""
        if isinstance(response, dict):
            # Try common paths for symbol
            if 'chart' in response and 'result' in response['chart']:
                results = response['chart']['result']
                if results and len(results) > 0:
                    return results[0].get('meta', {}).get('symbol', '')
            if 'quote' in response:
                quotes = response['quote']
                if quotes and len(quotes) > 0:
                    return quotes[0].get('symbol', '')
        return ''

    def _construct_data(self, json, response_field, **kwargs):
        """Construct data from response"""
        dates = kwargs.get('dates', False)
        
        if response_field in json:
            data = json[response_field]
            if dates:
                return self._format_data(data, dates)
            return data
        
        # Try to find data in nested structures
        if 'chart' in json and 'result' in json['chart']:
            return json['chart']['result']
        
        if 'quote' in json:
            return json['quote']
        
        return json
