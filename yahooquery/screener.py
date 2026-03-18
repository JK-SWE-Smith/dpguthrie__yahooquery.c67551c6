# stdlib
import re
from urllib import parse

from yahooquery.base import _YahooFinance
from yahooquery.constants import SCREENERS


class Screener(_YahooFinance):

    def __init__(self, **kwargs):
        """Initialize Screener instance"""
        super().__init__(**kwargs)

    def _construct_params(self, config, params):
        """Construct parameters for the screener request"""
        constructed = {
            'count': params.get('count', 25),
        }
        if config:
            constructed.update(config)
        return constructed

    def _construct_urls(self, config, params):
        """Construct URLs for the screener request"""
        screen_ids = params.get('screen_ids', [])
        if isinstance(screen_ids, str):
            screen_ids = screen_ids.split()
        
        urls = []
        for screen_id in screen_ids:
            url = f"https://query1.finance.yahoo.com/v7/finance/screener?scrId={parse.quote(screen_id)}"
            urls.append(url)
        return urls

    def _get_symbol(self, response, params, **kwargs):
        """Extract symbol data from response"""
        if 'quotes' in response:
            return response['quotes']
        return []

    def _check_screen_ids(self, screen_ids):
        """Validate screen IDs"""
        if isinstance(screen_ids, str):
            screen_ids = screen_ids.split()
        
        available = self.available_screeners
        for sid in screen_ids:
            if sid not in available:
                raise ValueError(f"Invalid screen_id: {sid}. Available: {available}")
        return screen_ids

    @property
    def available_screeners(self):
        """Return list of keys available to pass to
        :func:`Screener.get_screeners`
        """
        return list(SCREENERS.keys())

    def get_screeners(self, screen_ids, count=25):
        """Return list of predefined screeners from Yahoo Finance

        Parameters:
        screen_ids (str or list): Keys corresponding to list
            screen_ids = 'most_actives day_gainers'
            screen_ids = ['most_actives', 'day_gainers']
        count (int): Number of items to return, default=25
        """
        screen_ids = self._check_screen_ids(screen_ids)
        
        params = {
            'screen_ids': screen_ids,
            'count': count
        }
        
        config = {}
        for screen_id in screen_ids:
            if screen_id in SCREENERS:
                config.update(SCREENERS[screen_id])
        
        urls = self._construct_urls(config, params)
        params = self._construct_params(config, params)
        
        responses = []
        for url in urls:
            response = self._get_data(url, params)
            responses.append(response)
        
        return responses
