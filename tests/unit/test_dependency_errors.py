"""Known transport outages map to 503 without masking database programming errors."""
import unittest

import httpx
from fastapi import FastAPI
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import DBAPIError
from app.core.api_errors import install_dependency_error_handlers, install_v1_error_handlers


class DependencyErrors(unittest.IsolatedAsyncioTestCase):
    async def test_unavailable_vs_unexpected_database_error(self):
        for legacy in (False,True):
            app=FastAPI()
            if legacy:
                install_dependency_error_handlers(app,legacy=True)
            else:
                install_v1_error_handlers(app)

            @app.get('/redis')
            async def redis_error():
                raise RedisConnectionError('private internal connection')

            @app.get('/db')
            async def db_error():
                raise DBAPIError('private statement',{},ConnectionRefusedError('private host'),connection_invalidated=True)

            @app.get('/bad-query')
            async def invalid_query():
                raise DBAPIError('private statement',{},ValueError('programming error'),connection_invalidated=False)

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,raise_app_exceptions=False),base_url='http://test') as client:
                for path in ('/redis','/db'):
                    response=await client.get(path)
                    self.assertEqual(response.status_code,503)
                    self.assertNotIn('private',response.text)
                    if not legacy:
                        self.assertEqual(response.json()['error']['code'],'service_unavailable')
                response=await client.get('/bad-query')
                self.assertEqual(response.status_code,500)
                self.assertNotIn('private',response.text)
